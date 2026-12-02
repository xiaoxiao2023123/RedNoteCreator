import { requestJson } from "./api.js";
import { publicXhsUrl } from "./view-model.js";

const $ = (id) => document.getElementById(id);
const DEFAULTS = [
  { id: "deepseek", label: "DeepSeek", base_url: "https://api.deepseek.com", model: "deepseek-flash" },
  { id: "openai_compatible", label: "OpenAI 兼容服务", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  { id: "ollama", label: "本地 Ollama", base_url: "http://localhost:11434/v1", model: "qwen3:8b" },
];
let settings = null;
let research = null;
let dirty = false;
let loading = false;
let submitting = false;
let renderedJob = "";
let ownerGeneration = 0;
let currentCatalog = [];

const node = (tag, text = "", className = "") => {
  const element = document.createElement(tag);
  element.textContent = String(text ?? "");
  if (className) element.className = className;
  return element;
};
const rows = (value) => Array.isArray(value) ? value : [];
const api = (path, body) => requestJson(`/creator/${path}`, body === undefined ? {} : { method: "POST", body: JSON.stringify(body) });
function message(id, text, error = false) {
  $(id).textContent = text;
  $(id).classList.toggle("error-text", error);
}
function errorText(error) {
  const detail = error.details?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join("；");
  return error.name === "AbortError" ? "等待响应超时，配置可能已保存、分析也可能已在后台启动。请刷新页面检查进度，不要重复提交。" : error.message || "请求失败，请重试。";
}
function list(items) {
  const element = node("ul", "", "plain-list");
  for (const item of rows(items)) element.append(node("li", item));
  return element;
}
function sourceLink(source, fallback = "未找到对应来源") {
  const url = publicXhsUrl(source?.url);
  const element = node(url ? "a" : "span", source?.title || source?.source_id || fallback);
  if (url) { element.href = url; element.target = "_blank"; element.rel = "noopener noreferrer"; }
  return element;
}
function citations(items, sources) {
  const container = node("div", "", "research-citations");
  for (const item of rows(items)) {
    const citation = node("div");
    if (item.quote) citation.append(node("blockquote", item.quote));
    citation.append(sourceLink(sources.get(item.source_id)));
    container.append(citation);
  }
  return container;
}
function actions(items, sources) {
  const container = node("div");
  for (const item of rows(items)) {
    const card = node("article", "", "suggestion");
    card.append(node("h3", item.action), node("p", item.reason), citations(item.evidence, sources));
    container.append(card);
  }
  return container;
}
function block(title) {
  const section = node("section", "", "group");
  section.append(node("h3", title));
  return section;
}

function renderReport(report, job) {
  // URLs come only from the server's source manifest, never from model prose.
  const sources = new Map(rows(report.sources).map((source) => [source.source_id, source]));
  const output = $("research-report");
  output.replaceChildren();
  const usage = report.usage || job.usage || {};
  const generated = report.generated_at ? new Date(report.generated_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" }) : "时间未提供";
  output.append(node("p", `本次报告：${modelLabel(report.model || job.model || "")} · ${generated}${usage.total_tokens != null ? ` · ${usage.total_tokens} tokens` : ""}`, "subtle"));
  output.append(node("p", "结论仅针对本报告引用的来源作品；切换当前样本不会改写已经生成的报告。", "subtle"));
  const position = block("从这些作品看，你的定位是什么");
  position.append(node("p", report.positioning?.summary), citations(report.positioning?.evidence, sources));
  output.append(position);
  const own = block("逐篇看自己的作品");
  for (const item of rows(report.own_content)) {
    const card = node("article", "", "research-work");
    card.append(sourceLink(sources.get(item.source_id)), node("p", `核心观点：${item.main_point || "未提供"}`), node("p", `内容结构：${item.structure || "未提供"}`), node("p", `可保留：${item.strength || "未提供"}`), node("p", `可改进：${item.weakness || "未提供"}`));
    own.append(card);
  }
  output.append(own);
  const peers = block("同行具体值得学什么");
  if (!rows(report.peers).length) peers.append(node("p", "本次尚无近 30 天活跃同行的足够正文，先展示自己的作品分析；同行部分等待后续资料补齐。", "muted"));
  for (const peer of rows(report.peers)) {
    const firstEvidence = rows(peer.learn).flatMap((item) => rows(item.evidence))[0];
    const name = sources.get(firstEvidence?.source_id)?.creator_name || peer.creator_id;
    const card = node("article", "", "research-work");
    card.append(node("h3", name), node("p", peer.summary), node("h4", "与你的共同点"), list(peer.similarities), node("h4", "与你的区别"), list(peer.differences), actions(peer.learn, sources), node("p", `信息来源线索：${peer.sources || "未提供可核实的来源"}`, "muted"));
    peers.append(card);
  }
  output.append(peers);
  const latest = report.latest;
  if (latest) {
    const section = block("本次重点稿件，具体怎么改");
    section.append(sourceLink(sources.get(latest.source_id)), node("p", latest.diagnosis), actions(latest.changes, sources));
    section.append(node("p", "以下改写为建议稿，不代表已经发生的真实经历；涉及个人经历或成果的内容，请核实并替换后使用。", "muted"));
    section.append(node("h4", "标题备选"), list(latest.title_options), node("h4", "开头建议稿"), node("p", latest.opening, "rewrite-text"), node("h4", "内容提纲"), list(latest.outline), node("h4", "结尾建议稿"), node("p", latest.closing, "rewrite-text"));
    section.append(node("h4", "受众假设与验证"), node("p", "以下是基于作品内容的受众假设，需用实际浏览和互动反馈验证。", "muted"));
    for (const item of rows(latest.audience)) section.append(node("h3", item.segment), node("p", item.reason), node("p", `发布后验证：${item.validation}`, "muted"));
    section.append(node("h4", "下一次发布的小实验"), node("p", latest.experiment));
    output.append(section);
  }
  const limits = block("这份报告的范围与不足");
  limits.append(list(report.limitations));
  const manifest = node("details", "", "group");
  manifest.append(node("summary", `报告引用的 ${sources.size} 篇来源作品`));
  for (const source of sources.values()) {
    const row = node("p"); row.append(node("span", `${source.role === "own" ? "自己" : "同行"} · ${source.creator_name || ""} · `), sourceLink(source)); manifest.append(row);
  }
  output.append(limits, manifest);
}

function modelLabel(id) {
  return currentCatalog.find((item) => item.id === id)?.name
    || rows(settings?.models_catalog).find((item) => item.id === id)?.name
    || ({ "deepseek-flash": "DeepSeek-V4.1-Flash", "deepseek-v4-pro": "DeepSeek-V4-Pro" }[id])
    || id;
}
function renderAutomation(automation = research?.automation || settings?.automation) {
  const status = automation?.status || "off";
  const labels = { off: "尚未启用首轮自动分析", waiting_account: "等待连接账号", preparing: "正在准备少量样本", waiting_evidence: "等待正文采集", waiting_model: "等待其他分析完成，之后会自动继续", dispatching: "正在提交首轮分析", running: "模型正在分析", complete: "首轮分析已完成", failed: "自动分析失败，需要手动重试" };
  message("automation-status", `${labels[status] || "正在检查分析进度"}${automation?.message ? `：${automation.message}` : ""}`, status === "failed");
}
function updateRunButton() {
  const automation = research?.automation || settings?.automation;
  const waitingModel = automation?.status === "waiting_model";
  const running = research?.job?.status === "running" || ["dispatching", "running"].includes(automation?.status);
  const firstRoundPending = ["waiting_account", "preparing", "waiting_evidence"].includes(automation?.status) && !research?.job;
  $("research-run").hidden = !settings?.configured || firstRoundPending;
  $("research-run").disabled = submitting || waitingModel || running || !research?.ready || !settings?.configured || dirty;
  $("research-run").textContent = waitingModel ? "等待其他分析完成" : running ? "模型分析进行中" : research?.job?.status === "failed" || automation?.status === "failed" ? "手动重试分析" : "重新分析";
  const destination = settings ? modelLabel(settings.model) : "你保存的模型服务";
  $("research-disclosure").textContent = `首轮分析会将所选作品的标题、正文、作者信息和创作方向发送至 ${destination}，可能产生服务商费用。刷新页面不会重复调用模型；失败后需手动重试。${dirty ? "当前编辑尚未保存。" : ""}`;
}

function renderResearch(data) {
  research = data;
  $("research-strategy").value = data.strategy || "representative";
  const c = data.coverage || {};
  const sample = rows(data.sample);
  const bodies = sample.filter((item) => item.has_body).length;
  $("research-coverage").textContent = `本次样本覆盖：自己的 ${c.own_posts || 0} 篇（${c.own_bodies || 0} 篇有正文），${c.peer_creators || 0} 位同行的 ${c.peer_posts || 0} 篇（${c.peer_bodies || 0} 篇有正文）。本次选中 ${sample.length} 篇，其中 ${bodies} 篇有正文。`;
  $("research-sample-list").replaceChildren(...sample.map((item) => {
    const row = node("div", "", "sample-row");
    row.append(node("span", item.role === "own" ? "自己" : "同行", "chip"), sourceLink(item), node("span", item.has_body ? "已有正文" : item.detail_read ? "详情已读，未取得正文" : "缺正文，待补读", item.has_body ? "subtle" : "error-text"));
    return row;
  }));
  if (!sample.length) $("research-sample-list").append(node("p", "尚未选出可用作品。先采集自己的历史笔记和同行候选。", "empty"));
  message("research-ready", data.message || (data.ready ? "正文准备就绪，可以生成报告。" : "正文资料尚不完整，请先补读。"), !data.ready);
  renderAutomation(data.automation);
  const job = data.job;
  if (job?.status === "running") message("research-status", `正在使用 ${modelLabel(job.model)} 阅读所选正文，完成后自动展示。请勿重复提交。`);
  else if (job?.status === "failed") message("research-status", `分析失败：${job.error || "服务未提供具体原因"}`, true);
  else if (job?.status === "complete") message("research-status", job.stale ? "样本或模型设置已更新，下方保留上一次报告及其原始来源。需要分析当前样本时，可以手动重新分析。" : "深度报告已生成。结论基于下方列出的来源，受众描述仍需真实反馈验证。");
  const key = job ? `${job.id}:${job.status}` : `none:${data.automation?.status || "off"}`;
  if (key !== renderedJob) {
    renderedJob = key;
    if (!job) message("research-status", "当前账号与样本尚未生成深度报告。");
    if (job?.status === "complete" && job.report) renderReport(job.report, job);
    else $("research-report").replaceChildren(node("p", job?.status === "running" ? "正在生成新的正文分析报告…" : job?.status === "failed" ? "本次未生成报告，请根据错误处理后再发起。" : "尚未生成深度报告。保存模型配置后将自动开始首轮分析，进度会显示在上方。", "empty"));
  }
  updateRunButton();
}

async function refreshResearch() {
  if (loading) return;
  loading = true;
  const generation = ownerGeneration;
  try { const data = await api("research-state"); if (generation === ownerGeneration) renderResearch(data); }
  catch (error) { message("research-status", errorText(error), true); }
  finally { loading = false; }
}
function normalizedBase(value) { return String(value || "").trim().replace(/\/+$/, ""); }
function hasReusableKey() {
  return Boolean(settings?.has_api_key && settings.provider === $("model-provider").value
    && normalizedBase(settings.base_url) === normalizedBase($("model-base").value));
}
function syncProviderForm() {
  const provider = $("model-provider").value;
  $("model-base-field").hidden = provider === "deepseek";
  const saved = hasReusableKey();
  $("model-key").required = provider !== "ollama" && !saved;
  $("model-key").placeholder = saved ? "本机已保存；留空沿用" : provider === "ollama" ? "本地 Ollama 可留空" : "新用户请填写 API Key";
  $("model-key-hint").textContent = saved
    ? "本机已保存；留空沿用。密钥不会回显，输入新值可替换。"
    : provider === "ollama" ? "本地 Ollama 通常不需要 API Key。"
      : "此服务与地址尚无已保存密钥，请填写 API Key。密钥仅在本机保存。";
}
function populateModels(catalog, selected) {
  currentCatalog = rows(catalog).map((item) => typeof item === "string" ? { id: item, name: item } : item).filter((item) => item?.id);
  if (!currentCatalog.some((item) => item.id === selected)) currentCatalog.unshift({ id: selected, name: modelLabel(selected) });
  $("model-name").replaceChildren(...currentCatalog.map((item) => { const option = node("option", item.name || item.id); option.value = item.id; return option; }));
  $("model-name").value = selected;
}
function renderSettings(data) {
  settings = data;
  const providers = rows(data.providers).length ? data.providers : DEFAULTS;
  $("model-provider").replaceChildren(...providers.map((provider) => { const option = node("option", provider.label); option.value = provider.id; return option; }));
  $("model-provider").value = data.provider || "deepseek";
  $("model-base").value = data.base_url || DEFAULTS[0].base_url;
  populateModels(data.models_catalog, data.model || DEFAULTS[0].model);
  $("model-key").value = "";
  dirty = false;
  syncProviderForm();
  $("model-settings-summary").textContent = data.configured ? `${modelLabel(data.model)} · ${data.has_api_key ? "密钥已保存在本机" : "已配置本地服务"} · 修改设置` : "配置模型，自动完成首轮分析";
  $("model-settings").open = !data.configured;
  message("model-status", data.configured ? `已配置 ${modelLabel(data.model)}。${data.has_api_key ? "密钥保留在本机，可直接沿用。" : "本地服务无需 API Key。"}` : "填写 API Key 后保存，即可自动完成首轮分析。刷新模型列表不会保存配置或发送作品。");
  renderAutomation(data.automation);
  updateRunButton();
}
function modelPayload() {
  const payload = { provider: $("model-provider").value, base_url: $("model-base").value.trim(), model: $("model-name").value };
  if ($("model-key").value.trim()) payload.api_key = $("model-key").value.trim();
  return payload;
}
async function saveAndStart() {
  const button = $("model-save");
  button.disabled = true;
  try {
    const data = await api("model-settings", { ...modelPayload(), auto_analyze: true });
    renderSettings(data);
    message("model-status", `已保存 ${modelLabel(data.model)}，后台正在安排首轮分析。无需再点击生成。`);
    await refreshResearch();
  } catch (error) { message("model-status", errorText(error), true); }
  finally { button.disabled = false; }
}
async function refreshCatalog() {
  const button = $("model-catalog");
  button.disabled = true;
  const payload = modelPayload();
  try {
    message("model-status", "正在读取服务提供的模型列表；不会保存配置或发送作品…");
    const result = await api("model-catalog", payload);
    if ($("model-provider").value !== payload.provider || normalizedBase($("model-base").value) !== normalizedBase(payload.base_url)) return;
    populateModels(result.models, $("model-name").value);
    const balance = rows(result.balance).map((item) => `${item.currency} ${item.total_balance}`).join("、");
    message("model-status", `已读取 ${rows(result.models).length} 个可选模型${balance ? ` · 余额：${balance}` : ""}。当前选择与输入的密钥保持不变。`);
  } catch (error) { message("model-status", errorText(error), true); }
  finally { button.disabled = false; }
}
async function testSavedConnection() {
  $("model-test").disabled = true;
  try {
    const result = await api("model-test", {});
    const balance = rows(result.balance).map((item) => `${item.currency} ${item.total_balance}`).join("、");
    message("model-status", `${result.message || (result.ok ? "连接成功" : "连接失败")}${balance ? ` · 余额：${balance}` : ""}${dirty ? "。测试的是已保存配置；当前编辑尚未保存。" : ""}`, !result.ok);
  } catch (error) { message("model-status", errorText(error), true); }
  finally { $("model-test").disabled = false; }
}
$("model-form").addEventListener("input", () => { dirty = true; syncProviderForm(); updateRunButton(); });
$("model-provider").addEventListener("change", () => {
  const provider = rows(settings?.providers).find((item) => item.id === $("model-provider").value) || DEFAULTS.find((item) => item.id === $("model-provider").value);
  if (provider) { $("model-base").value = provider.base_url; populateModels([], provider.model); }
  $("model-key").value = "";
  dirty = true; syncProviderForm(); updateRunButton();
});
$("model-form").addEventListener("submit", (event) => { event.preventDefault(); void saveAndStart(); });
$("model-catalog").addEventListener("click", () => { if ($("model-form").reportValidity()) void refreshCatalog(); });
$("model-test").addEventListener("click", () => { void testSavedConnection(); });
$("research-refresh").addEventListener("click", () => { void refreshResearch(); });
$("research-prepare").addEventListener("click", async () => {
  $("research-prepare").disabled = true;
  try { const result = await api("research-prepare", {}); message("research-status", result.message || `已安排 ${result.queued} 个补读任务。`); await refreshResearch(); }
  catch (error) { message("research-status", errorText(error), true); }
  finally { $("research-prepare").disabled = false; }
});
async function selectResearch() {
  const strategy = $("research-strategy").value;
  $("research-strategy").disabled = true;
  $("research-resample").disabled = true;
  const generation = ownerGeneration;
  try {
    const data = await api("research-select", { strategy });
    if (generation === ownerGeneration) renderResearch(data);
  }
  catch (error) { message("research-status", errorText(error), true); }
  finally { $("research-strategy").disabled = false; $("research-resample").disabled = false; }
}
$("research-strategy").addEventListener("change", () => { void selectResearch(); });
$("research-resample").addEventListener("click", () => { void selectResearch(); });
$("research-run").addEventListener("click", async () => {
  submitting = true; updateRunButton();
  message("research-status", "正在提交本次所选正文到已保存的模型服务…");
  const generation = ownerGeneration;
  try { const job = await api("research-run", {}); if (generation === ownerGeneration) renderResearch({ ...research, job }); }
  catch (error) { message("research-status", errorText(error), true); }
  finally { submitting = false; updateRunButton(); }
});
window.addEventListener("rnc:owner-change", () => {
  ownerGeneration += 1; research = null; renderedJob = "";
  $("research-report").replaceChildren(node("p", "账号已切换，正在读取这个账号的样本与报告。", "empty"));
  $("research-sample-list").replaceChildren();
  message("research-coverage", "正在读取当前账号的样本…");
  message("research-ready", "正在检查正文覆盖…");
  updateRunButton(); void refreshResearch();
});
void api("model-settings").then(renderSettings).catch((error) => message("model-status", errorText(error), true));
void refreshResearch();
setInterval(() => { if (!document.hidden) void refreshResearch(); }, 5000);
