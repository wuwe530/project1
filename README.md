# 汉字迷盒 · 猜字谜 AI 小助手

一个基于 **FastAPI + DeepSeek** 的汉字字谜（猜灯谜）网页应用。AI 助手「迷盒」负责出题、判题、给提示和讲解思路，支持多轮对话、历史会话保存与删除。

## ✨ 功能特性

- **AI 猜谜对话**：由 DeepSeek（`deepseek-chat`）驱动，支持拆字、会意、谐音、典故等题型。
- **三档难度**：简单 / 中等 / 困难，用户可自由指定，默认简单。
- **判题与提示**：答对给出谜底、解释与解题思路；答错先给提示，连续答错三次后才公布答案。
- **多会话管理**：新建会话、查看历史会话、删除会话，对话记录以 JSON 文件持久化到 `sessions/` 目录。
- **并发安全**：同一会话加锁串行处理；会话写入采用临时文件 + 原子替换，避免写坏历史。
- **统一异常处理**：对超时、限流、AI 服务不可用、参数校验失败等返回结构化 JSON 响应。
- **响应式前端**：原生 HTML / CSS / JavaScript，侧边栏历史会话 + 聊天主区，适配移动端。

## 🧩 项目结构

```
汉字迷盒/
├── main.py              # FastAPI 后端：路由、会话存储、AI 调用、异常处理
├── requirements.txt    # Python 依赖
├── .gitignore
├── sessions/            # 会话记录（JSON，运行时生成）
└── static/
    ├── index.html       # 页面结构
    ├── style.css        # 样式
    └── app.js           # 前端交互逻辑
```

## 🔧 技术栈

- 后端：Python 3.9+、FastAPI、Uvicorn、Pydantic
- AI：OpenAI 兼容 SDK，接入 DeepSeek API
- 前端：原生 HTML / CSS / JavaScript（无框架）
- 存储：本地 JSON 文件（无数据库）

## 🚀 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置 API 密钥

在环境变量中设置 DeepSeek 密钥（未配置时聊天接口返回 503）：

```bash
# Windows PowerShell
$env:DEEPSEEK_API_KEY = "你的 DeepSeek API Key"

# macOS / Linux
export DEEPSEEK_API_KEY="你的 DeepSeek API Key"
```

### 3. 启动服务

```bash
python main.py
```

默认监听 `http://127.0.0.1:8000`，浏览器打开即可使用。接口文档见 `http://127.0.0.1:8000/docs`。

## 📡 API 接口

| 方法   | 路径                        | 说明               |
| ------ | --------------------------- | ------------------ |
| GET    | `/`                         | 前端页面           |
| POST   | `/api/sessions`             | 创建新会话         |
| GET    | `/api/chat`                 | 获取会话 ID 列表   |
| GET    | `/api/sessions/{session_id}`| 获取单个会话详情   |
| DELETE | `/api/sessions/{session_id}`| 删除会话           |
| POST   | `/api/chat`                 | 发送消息并获取 AI 回复 |

统一响应格式：

```json
{ "code": 200, "message": "请求成功", "data": "AI 回复内容" }
```

## 🗒️ 会话数据说明

每条会话对应 `sessions/<会话ID>.json`，结构如下：

```json
{
  "current_session": "2026-10-31_18-33-17",
  "message": [
    { "role": "user", "content": "..." },
    { "role": "assistant", "content": "..." }
  ]
}
```

> 会话数据为本地运行产物，默认不纳入版本管理（见 `.gitignore`）。

## ⚠️ 备注

- AI 生成的字谜仅供娱乐，谜底可能不唯一。
- 请妥善保管 API 密钥，不要把密钥提交到仓库。
