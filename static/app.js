/* ==========================================================
   汉字迷盒 · 前端交互逻辑
   ========================================================== */

(function () {
  "use strict";

  // ---------- DOM ----------
  const $ = (id) => document.getElementById(id);

  const els = {
    sidebar: $("sidebar"),
    backdrop: $("backdrop"),
    sessionList: $("sessionList"),
    newBtn: $("newSessionBtn"),
    refreshBtn: $("refreshBtn"),
    deleteBtn: $("deleteBtn"),
    menuBtn: $("menuBtn"),
    topbarTitle: $("topbarTitle"),
    chatArea: $("chatArea"),
    messages: $("messages"),
    welcome: $("welcome"),
    input: $("input"),
    sendBtn: $("sendBtn"),
    toast: $("toast"),
  };

  // ---------- 状态 ----------
  let sessions = [];
  let currentSessionId = null;
  let sending = false;
  let toastTimer = null;

  // ---------- 工具 ----------
  function toast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.remove("show"), 2200);
  }

  /** 将 2026-10-31_12-34-56 格式化为友好时间 */
  function formatLabel(id) {
    const m = /^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})$/.exec(id);
    if (!m) return id;
    const [, y, mo, d, h, mi] = m;
    const date = new Date(`${y}-${mo}-${d}T${h}:${mi}:00`);
    if (isNaN(date.getTime())) return id;

    const now = new Date();
    const hm = `${h}:${mi}`;
    const sameDay = date.toDateString() === now.toDateString();

    const yest = new Date(now);
    yest.setDate(now.getDate() - 1);
    const isYest = date.toDateString() === yest.toDateString();

    if (sameDay) return `今天 ${hm}`;
    if (isYest) return `昨天 ${hm}`;
    if (date.getFullYear() === now.getFullYear()) return `${mo}-${d} ${hm}`;
    return `${y}-${mo}-${d}`;
  }

  /** 安全的 fetch JSON */
  async function fetchJSON(url, options) {
    const res = await fetch(url, options);
    let json;
    try {
      json = await res.json();
    } catch (e) {
      throw new Error("响应解析失败");
    }
    if (!res.ok || (json && json.code !== 200)) {
      throw new Error((json && json.message) || `请求失败 (${res.status})`);
    }
    return json.data;
  }

  // ---------- 侧边栏（移动端） ----------
  function openSidebar() {
    els.sidebar.classList.add("open");
    els.backdrop.classList.add("show");
  }

  function closeSidebar() {
    els.sidebar.classList.remove("open");
    els.backdrop.classList.remove("show");
  }

  // ---------- 渲染：会话列表 ----------
  function renderSessionList() {
    els.sessionList.innerHTML = "";

    if (!sessions.length) {
      const li = document.createElement("li");
      li.className = "empty-tip";
      li.textContent = "还没有会话，点上方「新建会话」开始吧";
      els.sessionList.appendChild(li);
      return;
    }

    const frag = document.createDocumentFragment();

    sessions.forEach((id) => {
      const li = document.createElement("li");
      li.className = "session-item" + (id === currentSessionId ? " active" : "");
      li.dataset.id = id;

      const title = document.createElement("span");
      title.className = "s-title";
      title.textContent = formatLabel(id);

      const sub = document.createElement("span");
      sub.className = "s-sub";
      sub.textContent = id.replace("_", " ");

      li.append(title, sub);
      li.addEventListener("click", () => openSession(id));
      frag.appendChild(li);
    });

    els.sessionList.appendChild(frag);
  }

  function updateHeader() {
    els.topbarTitle.textContent = currentSessionId
      ? "会话 · " + formatLabel(currentSessionId)
      : "汉字迷盒";
    els.deleteBtn.disabled = !currentSessionId || sending;
  }

  // ---------- 渲染：消息 ----------
  function showWelcome() {
    els.welcome.hidden = false;
  }

  function hideWelcome() {
    els.welcome.hidden = true;
  }

  function scrollToBottom(smooth) {
    const el = els.chatArea;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }

  /**
   * 追加一条消息气泡
   * @returns {HTMLElement}
   */
  function appendMessage(role, content, animate) {
    const isUser = role === "user";
    const isError = role === "error";

    const msg = document.createElement("div");
    msg.className = "msg " + (isUser ? "user" : isError ? "ai error" : "ai");
    if (animate === false) msg.style.animation = "none";

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = isUser ? "我" : "谜";

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = String(content ?? "");

    msg.append(avatar, bubble);
    els.messages.appendChild(msg);
    return msg;
  }

  function showTyping() {
    const msg = document.createElement("div");
    msg.className = "msg ai";
    msg.dataset.typing = "1";

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = "谜";

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.innerHTML = '<span class="typing"><i></i><i></i><i></i></span>';

    msg.append(avatar, bubble);
    els.messages.appendChild(msg);
    scrollToBottom(true);
    return msg;
  }

  function resetChat() {
    els.messages.innerHTML = "";
    showWelcome();
    updateHeader();
  }

  // ---------- 接口调用 ----------
  async function loadSessions(silent) {
    try {
      const data = await fetchJSON("/api/chat");
      sessions = Array.isArray(data) ? data : [];
      renderSessionList();
    } catch (e) {
      if (!silent) toast("加载会话列表失败：" + e.message);
    }
  }

  async function createSession(quiet) {
    try {
      const data = await fetchJSON("/api/sessions", { method: "POST" });
      currentSessionId = data.current_session;
      resetChat();
      sessions = [currentSessionId, ...sessions.filter((s) => s !== currentSessionId)];
      renderSessionList();
      if (!quiet) toast("已创建新会话");
      els.input.focus();
      return true;
    } catch (e) {
      toast("创建会话失败：" + e.message);
      return false;
    }
  }

  async function openSession(id) {
    if (sending) return;
    try {
      const data = await fetchJSON("/api/sessions/" + encodeURIComponent(id));
      currentSessionId = id;

      const list = Array.isArray(data && data.message) ? data.message : [];
      els.messages.innerHTML = "";

      if (!list.length) {
        showWelcome();
      } else {
        hideWelcome();
        list.forEach((m) => {
          const role = m && m.role === "user" ? "user" : "assistant";
          appendMessage(role, m && m.content, false);
        });
        scrollToBottom(false);
      }

      updateHeader();
      renderSessionList();
      closeSidebar();
    } catch (e) {
      toast("打开会话失败：" + e.message);
    }
  }

  async function deleteSession() {
    if (!currentSessionId) return;
    if (!confirm("确定删除当前会话？删除后不可恢复。")) return;

    const target = currentSessionId;
    try {
      await fetchJSON("/api/sessions/" + encodeURIComponent(target), {
        method: "DELETE",
      });
      sessions = sessions.filter((s) => s !== target);
      currentSessionId = null;
      resetChat();
      renderSessionList();
      toast("会话已删除");
    } catch (e) {
      toast("删除失败：" + e.message);
    }
  }

  // ---------- 发送消息 ----------
  async function sendMessage(text) {
    const content = (text || "").trim();
    if (!content || sending) return;

    // 没有会话则先创建
    if (!currentSessionId) {
      const ok = await createSession(true);
      if (!ok) return;
    }

    sending = true;
    hideWelcome();
    els.sendBtn.disabled = true;
    updateHeader();

    appendMessage("user", content, true);
    scrollToBottom(true);

    els.input.value = "";
    autoResize();
    updateSendState();

    const typing = showTyping();

    try {
      const reply = await fetchJSON("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: currentSessionId,
          message: content,
        }),
      });

      typing.remove();
      appendMessage("assistant", reply, true);
      scrollToBottom(true);

      // 静默刷新侧边栏，保证新建的会话出现在列表里
      loadSessions(true);
    } catch (e) {
      typing.remove();
      appendMessage("error", "⚠ " + e.message, true);
      scrollToBottom(true);
    } finally {
      sending = false;
      updateSendState();
      updateHeader();
      els.input.focus();
    }
  }

  // ---------- 输入框状态 ----------
  function autoResize() {
    const el = els.input;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 148) + "px";
  }

  function updateSendState() {
    els.sendBtn.disabled =
      sending || els.input.value.trim().length === 0;
  }

  // ---------- 事件绑定 ----------
  function bindEvents() {
    // 新建会话
    els.newBtn.addEventListener("click", () => {
      createSession(false);
      closeSidebar();
    });

    // 刷新列表
    els.refreshBtn.addEventListener("click", async () => {
      await loadSessions(false);
      toast("列表已刷新");
    });

    // 删除会话
    els.deleteBtn.addEventListener("click", deleteSession);

    // 移动端菜单
    els.menuBtn.addEventListener("click", openSidebar);
    els.backdrop.addEventListener("click", closeSidebar);

    // 输入
    els.input.addEventListener("input", () => {
      autoResize();
      updateSendState();
    });

    els.input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendMessage(els.input.value);
      }
    });

    // 发送
    els.sendBtn.addEventListener("click", () => sendMessage(els.input.value));

    // 快捷提示
    els.welcome.addEventListener("click", (e) => {
      const btn = e.target.closest(".suggestion");
      if (!btn) return;
      const prompt = btn.dataset.prompt || btn.textContent.trim();
      sendMessage(prompt);
    });
  }

  // ---------- 初始化 ----------
  async function init() {
    bindEvents();
    autoResize();
    updateSendState();
    updateHeader();

    await loadSessions(true);

    // 默认不自动打开旧会话，展示欢迎页
    showWelcome();
    els.input.focus();
  }

  document.addEventListener("DOMContentLoaded", init);
})();