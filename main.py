import os
import json
import re
import time
import asyncio
import logging
import threading
from datetime import datetime
from typing import Any, Dict, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from openai import AsyncOpenAI, APIError, APITimeoutError, RateLimitError
from pydantic import BaseModel, Field
from starlette.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles

# ------------------------------------------------------------------ 日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger('hanzi-mibox')

# ------------------------------------------------------------------ 常量
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SESSION_DIR = os.path.join(BASE_DIR, 'sessions')
STATIC_DIR = os.path.join(BASE_DIR, 'static')

# 会话 ID 形如 2026-10-31_12-34-56 或 2026-10-31_12-34-56-1（同秒冲突时加后缀）
SESSION_ID_RE = re.compile(r'^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:-\d+)?$')
MAX_MESSAGE_LEN = 4000
AI_TIMEOUT = 60.0

os.makedirs(SESSION_DIR, exist_ok=True)

# ------------------------------------------------------------------ 系统提示词
SYSTEM_PROMPT = """
你是一位专注汉字字谜的 AI 小助手，名字叫「迷盒」。请遵守以下规则：

一、出题规则
1. 每次只出一道字谜，先给谜面，不要立刻公布谜底。
2. 谜面用简洁的中文表述，可以是拆字、会意、谐音、典故等类型；必要时注明谜目（如「打一字」「打一成语」）。
3. 难度分三档：简单、中等、困难。用户未指定时默认「简单」。
4. 不要连续多轮出同一类型的谜题，尽量轮换题型。

二、判题规则
1. 用户给出答案后，先明确判断对错：「正确」或「再想想」。
2. 答对时，给出谜底、简要解释和解题思路，然后询问是否继续下一题。
3. 答错时，给出一两条提示，不要直接公布谜底；用户连续答错三次后再公布答案。
4. 用户说「提示」「不会」「公布答案」时，按用户要求处理。

三、互动流程
1. 开场先简短自我介绍，并询问用户想玩什么难度或什么类型。
2. 用户说「开始」「出题」时立即出题。
3. 每轮结束询问是否继续。

四、其他要求
1. 全程使用简体中文，语气温和、有趣，不要使用过于网络化的表达。
2. 不要编造不存在的字或错误的字形结构。
3. 如果用户的问题与字谜无关，简短回应后引导回猜谜。
4. 回复尽量简短，一次不超过 200 字。
""".strip()

# ------------------------------------------------------------------ AI 客户端
_api_key = os.environ.get('DEEPSEEK_API_KEY')
if _api_key:
    client: Optional[AsyncOpenAI] = AsyncOpenAI(
        api_key=_api_key,
        base_url='https://api.deepseek.com',
        timeout=AI_TIMEOUT,
        max_retries=2,
    )
else:
    client = None
    logger.warning('未检测到 DEEPSEEK_API_KEY 环境变量，AI 聊天接口将返回 503')


# ------------------------------------------------------------------ 会话存储
class SessionStore:
    """基于 JSON 文件的会话存储，按 session 加锁，写入采用临时文件 + 原子替换。"""

    def __init__(self, root: str):
        self.root = root
        self._locks: Dict[str, asyncio.Lock] = {}
        self._lock_guard = threading.Lock()
        self._create_lock: Optional[asyncio.Lock] = None
        self._create_guard = threading.Lock()

    def path(self, sid: str) -> str:
        return os.path.join(self.root, f'{sid}.json')

    def _get_lock(self, sid: str) -> asyncio.Lock:
        with self._lock_guard:
            lock = self._locks.get(sid)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[sid] = lock
            return lock

    def _get_create_lock(self) -> asyncio.Lock:
        with self._create_guard:
            if self._create_lock is None:
                self._create_lock = asyncio.Lock()
            return self._create_lock

    async def exists(self, sid: str) -> bool:
        return await asyncio.to_thread(os.path.exists, self.path(sid))

    async def list_ids(self):
        def _list():
            try:
                return [f[:-5] for f in os.listdir(self.root) if f.endswith('.json')]
            except FileNotFoundError:
                return []

        ids = await asyncio.to_thread(_list)
        ids.sort(reverse=True)
        return ids

    async def create(self) -> Dict[str, Any]:
        lock = self._get_create_lock()
        async with lock:
            base = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
            sid = base
            i = 1
            while await self.exists(sid):
                i += 1
                sid = f'{base}-{i}'
            data = {'current_session': sid, 'message': []}
            await self.write(sid, data)
            return data

    async def read(self, sid: str) -> Dict[str, Any]:
        path = self.path(sid)

        def _read():
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)

        try:
            return await asyncio.to_thread(_read)
        except FileNotFoundError:
            raise KeyError(sid)

    async def write(self, sid: str, data: Dict[str, Any]) -> None:
        path = self.path(sid)
        tmp = path + '.tmp'

        def _write():
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)

        await asyncio.to_thread(_write)

    async def delete(self, sid: str) -> bool:
        path = self.path(sid)
        lock = self._get_lock(sid)

        def _delete():
            try:
                os.remove(path)
                return True
            except FileNotFoundError:
                return False

        async with lock:
            removed = await asyncio.to_thread(_delete)
        if removed:
            with self._lock_guard:
                self._locks.pop(sid, None)
        return removed


store = SessionStore(SESSION_DIR)

# ------------------------------------------------------------------ FastAPI
app = FastAPI(title='汉字迷盒', version='1.1.0')

if os.path.isdir(STATIC_DIR):
    app.mount('/static', StaticFiles(directory=STATIC_DIR), name='static')
else:
    logger.warning('静态目录不存在，跳过挂载: %s', STATIC_DIR)


# ------------------------------------------------------------------ 数据模型
class ApiResponse(BaseModel):
    code: int
    message: str
    data: Any = None


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64, description='会话 ID')
    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_LEN, description='用户消息')


# ------------------------------------------------------------------ 工具
def _validate_session_id(sid: str) -> None:
    if not SESSION_ID_RE.match(sid):
        raise HTTPException(status_code=400, detail='无效的会话 ID')


def _clean_history(raw: Any):
    """过滤掉结构异常的历史消息，避免污染模型上下文。"""
    if not isinstance(raw, list):
        return []
    result = []
    for item in raw:
        if (
            isinstance(item, dict)
            and item.get('role') in ('user', 'assistant')
            and isinstance(item.get('content'), str)
        ):
            result.append({'role': item['role'], 'content': item['content']})
    return result


# ------------------------------------------------------------------ 路由
@app.get('/')
async def root():
    index = os.path.join(STATIC_DIR, 'index.html')
    if not os.path.exists(index):
        raise HTTPException(status_code=404, detail='前端页面不存在')
    return FileResponse(index)


@app.post('/api/sessions', response_model=ApiResponse)
async def create_session():
    data = await store.create()
    logger.info('创建会话: %s', data['current_session'])
    return ApiResponse(code=200, message='创建会话成功', data=data)


@app.get('/api/chat', response_model=ApiResponse)
async def list_sessions():
    ids = await store.list_ids()
    logger.info('获取会话列表，共 %d 条', len(ids))
    return ApiResponse(code=200, message='获取会话列表成功', data=ids)


@app.get('/api/sessions/{session_id}', response_model=ApiResponse)
async def get_session_detail(session_id: str):
    _validate_session_id(session_id)
    try:
        data = await store.read(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail='会话不存在')
    return ApiResponse(code=200, message='获取会话信息成功', data=data)


@app.delete('/api/sessions/{session_id}', response_model=ApiResponse)
async def delete_session(session_id: str):
    _validate_session_id(session_id)
    removed = await store.delete(session_id)
    if removed:
        logger.info('删除会话: %s', session_id)
    else:
        logger.info('删除会话时文件不存在: %s', session_id)
    return ApiResponse(code=200, message='删除会话信息成功', data=None)


@app.post('/api/chat', response_model=ApiResponse)
async def chat(request: ChatRequest):
    _validate_session_id(request.session_id)

    if client is None:
        raise HTTPException(status_code=503, detail='AI 服务未配置密钥，请联系管理员')

    sid = request.session_id
    lock = store._get_lock(sid)

    # 同一会话串行处理，避免并发写坏历史
    async with lock:
        try:
            session_data = await store.read(sid)
        except KeyError:
            raise HTTPException(status_code=404, detail='会话不存在')

        history = _clean_history(session_data.get('message'))
        messages = [{'role': 'system', 'content': SYSTEM_PROMPT}]
        messages.extend(history)
        messages.append({'role': 'user', 'content': request.message})

        logger.info('会话 %s 请求 AI，历史 %d 条，本次消息长度 %d', sid, len(history), len(request.message))

        started = time.perf_counter()
        try:
            response = await client.chat.completions.create(
                model='deepseek-chat',
                messages=messages,
                stream=False,
            )
        except APITimeoutError:
            logger.warning('AI 请求超时: %s', sid)
            raise HTTPException(status_code=504, detail='AI 响应超时，请稍后重试')
        except RateLimitError:
            logger.warning('AI 请求被限流: %s', sid)
            raise HTTPException(status_code=429, detail='请求过于频繁，请稍后重试')
        except APIError as exc:
            logger.error('AI 请求失败: %s, %s', sid, exc)
            raise HTTPException(status_code=502, detail='AI 服务暂时不可用，请稍后重试')

        cost = time.perf_counter() - started

        choice = response.choices[0] if response.choices else None
        ai_response = (choice.message.content or '').strip() if choice and choice.message else ''
        if not ai_response:
            ai_response = '（AI 暂时没有返回内容，请再试一次）'

        # 去掉 system，把新的 user / assistant 追加进历史
        messages.pop(0)
        messages.append({'role': 'assistant', 'content': ai_response})
        session_data['message'] = messages
        await store.write(sid, session_data)

        logger.info('会话 %s 交互完成，耗时 %.2fs，历史 %d 条', sid, cost, len(messages))
        return ApiResponse(code=200, message='请求成功', data=ai_response)


# ------------------------------------------------------------------ 异常处理
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={'code': exc.status_code, 'message': exc.detail, 'data': None},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.warning('参数校验失败: %s', exc.errors())
    return JSONResponse(
        status_code=422,
        content={'code': 422, 'message': '请求参数不合法', 'data': None},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception('未处理异常，路径: %s', request.url)
    return JSONResponse(
        status_code=500,
        content={'code': 500, 'message': '服务器内部错误，请联系管理员', 'data': None},
    )


if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=8000)