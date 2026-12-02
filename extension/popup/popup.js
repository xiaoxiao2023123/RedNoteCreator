const $ = (id) => document.getElementById(id);
let loaded = false;

function notice(message, error = false) {
  $("notice").textContent = message;
  $("notice").dataset.error = String(error);
  $("notice").hidden = !message;
}

async function send(message) {
  const result = await chrome.runtime.sendMessage(message);
  if (!result?.ok) throw new Error(result?.error || "扩展后台未响应，请重新加载扩展。");
  return result;
}

function showDiagnostics(state) {
  const version = typeof state.extension_version === "string" && state.extension_version.trim();
  const capabilities = Array.isArray(state.capabilities) ? state.capabilities : null;
  const supportsDetail = capabilities?.includes("detail");
  $("extension-version").textContent = version
    ? `扩展后台版本：${version}` : "扩展后台版本：未知，请重新加载扩展。";
  $("extension-capabilities").textContent = !capabilities
    ? "正文补读：未知，当前后台未声明能力。"
    : supportsDetail ? "正文补读：支持（detail）" : "正文补读：不支持，请更新并重新加载扩展。";

  $("extension-capabilities").textContent += capabilities?.includes("performance")
    ? "\n每日表现采集：支持，需绑定创作者后台账号并保持 Chrome 与本机服务运行。"
    : "\n每日表现采集：未声明，请更新扩展。";

  const collector = state.collector;
  let message;
  let matches = false;
  if (!version || !capabilities) {
    message = "无法确认正在运行的扩展版本。请在扩展管理页重新加载正确目录，再刷新此处。";
  } else if (!state.connected) {
    message = "本机服务未连接，暂时无法核对采集能力。";
  } else if (!supportsDetail) {
    message = "扩展尚未声明正文补读能力，无法确认可执行补读任务。";
  } else if (!collector || typeof collector.supports_detail !== "boolean") {
    message = "服务端未提供采集能力诊断，暂时无法确认匹配。";
  } else if (typeof collector.last_seen_at !== "string" || !Number.isFinite(Date.parse(collector.last_seen_at))) {
    message = "服务端尚未收到采集检查，请等待下一次检查后刷新。";
  } else {
    const seenAt = new Date(collector.last_seen_at).toLocaleString("zh-CN", {
      hour12: false, timeZone: "Asia/Shanghai",
    });
    matches = collector.supports_detail;
    message = matches
      ? "声明一致：服务最近收到的采集请求支持正文补读。"
      : "声明不一致：服务最近收到的请求未声明正文补读。请检查是否仍启用旧扩展，并重新加载正确目录。";
    message += `\n最近收到：${seenAt}（北京时间）。此记录反映最近一次请求，不区分同时启用的多个扩展。`;
  }
  $("collector-compatibility").textContent = message;
  $("collector-compatibility").dataset.matches = String(matches);
}

async function refresh() {
  let state;
  try { state = await send({ type: "GET_STATUS" }); }
  catch (error) { showDiagnostics({ connected: false }); throw error; }
  showDiagnostics(state);
  $("status").textContent = state.connected ? "已连接本地服务" : "本地服务未连接";
  $("status-dot").dataset.connected = String(state.connected);
  $("task-status").textContent = state.active_task
    ? `正在采集 · 待回传 ${state.pending_results || 0} 项`
    : `暂无正在执行的任务 · 待回传 ${state.pending_results || 0} 项`;
  const clock = (timestamp) => new Date(timestamp).toLocaleTimeString("zh-CN", { hour12: false, timeZone: "Asia/Shanghai" });
  const nextPoll = Number(state.next_poll_at) || 0;
  const previousPoll = Number(state.last_poll_at) || 0;
  const reason = { server_wait: "后端要求等待", retry: "等待重试", idle: "定时检查", running: "采集进行中" }[state.waiting_reason] || "";
  const schedule = nextPoll > 0
    ? `下次检查：${clock(nextPoll)}（北京时间）${reason ? ` · ${reason}` : ""}`
    : state.active_task || state.waiting_reason === "running"
      ? "当前任务完成后会安排下一次检查。"
      : "扩展尚未报告下次检查时间，可点击「检查采集任务」查看。";
  $("poll-status").textContent = schedule + (previousPoll > 0 ? `\n最近检查：${clock(previousPoll)}（北京时间）` : "");
  $("background-error").textContent = state.error ? `后台错误：${state.error}` : "";
  $("background-error").hidden = !state.error;
  if (!loaded) { $("backend-url").value = state.backend_url; loaded = true; }
  if (!state.connected && !state.error) notice("请先运行 rednote-creator serve，再刷新连接。", true);
}

function action(id, handler) {
  $(id).addEventListener("click", async () => {
    $(id).disabled = true;
    try { await handler(); } catch (error) { notice(error.message || "操作失败，请重试。", true); }
    finally { $(id).disabled = false; }
  });
}

action("refresh", async () => { notice(""); await refresh(); });
action("open-workspace", () => send({ type: "OPEN_WORKSPACE" }));
action("open-xhs", () => chrome.tabs.create({ url: "https://www.xiaohongshu.com/" }));
action("sync", async () => {
  notice("");
  await send({ type: "SYNC_NOW" });
  await refresh();
});
$("backend-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  try {
    const url = new URL($("backend-url").value);
    if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || url.pathname !== "/" || url.username || url.password || url.search || url.hash) throw new Error("请输入本机服务地址，例如 http://127.0.0.1:18421，不包含路径、账号或参数。");
    const result = await send({ type: "SET_BACKEND", backend_url: url.origin });
    $("backend-url").value = result.backend_url;
    await refresh();
    if ($("status-dot").dataset.connected === "true") notice("后端地址已保存。");
  } catch (error) { notice(error.message || "保存失败，请重试。", true); }
  finally { button.disabled = false; }
});
void refresh().catch((error) => {
  $("status").textContent = "连接检查失败";
  notice(error.message || "请从已安装的扩展打开此页面。", true);
});
