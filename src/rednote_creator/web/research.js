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
  return error.name === "AbortError" ? "请求超时，请刷新状态查看结果。已提交的报告任务可能仍在后台运行。" : error.message || "请求失败，请重试。";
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
  output.append(node("p", `本次报告：${report.provider || job.provider || ""} / ${report.model || job.model || ""} · ${generated}${usage.total_tokens != null ? ` · ${usage.total_tokens} tokens` : ""}`, "subtle"));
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
  if (!rows(report.peers).length) peers.append(node("p", "本次没有形成足够的同行分析，请查看样本与限制。", "muted"));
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
    section.append(node("h4", "标题备选"), list(latest.title_options), node("h4", "开头建议"), node("p", latest.opening, "rewrite-text"), node("h4", "内容提纲"), list(latest.outline), node("h4", "结尾建议"), node("p", latest.closing, "rewrite-text"));
    section.append(node("h4", "受众假设与验证"));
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

function updateRunButton() {
  const running = research?.job?.status === "running";
  $("research-run").disabled = submitting || running || !research?.ready || !settings?.configured || dirty;
  $("research-run").textContent = running ? "模型分析进行中" : "发送所选正文并生成报告";
  const destination = settings ? `${settings.provider} / ${settings.model}（${settings.base_url}）` : "你保存的模型服务";
  $("research-disclosure").textContent = `点击生成会把上方所选作品的标题、正文、作者信息和你的创作方向发送至 ${destination}。远程模型可能按用量收费；不会自动调用模型。${dirty ? "当前设置尚未保存，请先保存。" : ""}`;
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
  const job = data.job;
  if (job?.status === "running") message("research-status", `正在使用 ${job.provider} / ${job.model} 阅读所选正文，完成后自动展示。请勿重复提交。`);
  else if (job?.status === "failed") message("research-status", `分析失败：${job.error || "服务未提供具体原因"}`, true);
  else if (job?.status === "complete") message("research-status", job.stale ? "样本或模型设置已更新，下方保留上一次报告及其原始来源。需要分析当前样本时，请点击生成新报告。" : "深度报告已生成。结论基于下方列出的来源，受众描述仍需真实反馈验证。");
  const key = job ? `${job.id}:${job.status}` : "none";
  if (key !== renderedJob) {
    renderedJob = key;
    if (!job) message("research-status", "当前账号与样本尚未生成深度报告。");
    if (job?.status === "complete" && job.report) renderReport(job.report, job);
    else $("research-report").replaceChildren(node("p", job?.status === "running" ? "正在生成新的正文分析报告…" : job?.status === "failed" ? "本次未生成报告，请根据错误处理后再发起。" : "尚未生成深度报告。先配置模型、检查样本正文，再由你点击生成。", "empty"));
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
function renderSettings(data) {
  settings = data;
  const providers = rows(data.providers).length ? data.providers : DEFAULTS;
  $("model-provider").replaceChildren(...providers.map((provider) => { const option = node("option", provider.label); option.value = provider.id; return option; }));
  $("model-provider").value = data.provider || "deepseek";
  $("model-base").value = data.base_url || DEFAULTS[0].base_url;
  $("model-name").value = data.model || DEFAULTS[0].model;
  $("model-key").value = "";
  $("model-key-hint").textContent = data.has_api_key ? "已保存密钥，留空保留同一服务与地址的密钥。更换服务或地址后需重新输入。" : "密钥不会回显；本地 Ollama 通常不需要 API Key。";
  dirty = false;
  message("model-status", data.configured ? `已保存 ${data.provider} / ${data.model}，可以测试连接。` : "请完成模型配置后保存；连接测试不会提交作品正文。");
  updateRunButton();
}
async function saveSettings() {
  const payload = { provider: $("model-provider").value, base_url: $("model-base").value.trim(), model: $("model-name").value.trim() };
  if ($("model-key").value.trim()) payload.api_key = $("model-key").value.trim();
  const data = await api("model-settings", payload);
  renderSettings(data);
}
async function modelAction(test) {
  const buttons = $("model-form").querySelectorAll("button");
  buttons.forEach((button) => { button.disabled = true; });
  try {
    await saveSettings();
    if (test) {
      message("model-status", "正在测试已保存的模型连接…");
      const result = await api("model-test", {});
      $("available-models").replaceChildren(...rows(result.models).map((model) => { const option = node("option"); option.value = model; return option; }));
      const balance = rows(result.balance).map((item) => `${item.currency} ${item.total_balance}`).join("、");
      message("model-status", `${result.message || (result.ok ? "连接成功" : "连接失败")}${balance ? ` · 余额：${balance}` : ""}`, !result.ok);
    }
  } catch (error) { message("model-status", errorText(error), true); }
  finally { buttons.forEach((button) => { button.disabled = false; }); }
}
$("model-form").addEventListener("input", () => { dirty = true; updateRunButton(); });
$("model-provider").addEventListener("change", () => {
  const provider = rows(settings?.providers).find((item) => item.id === $("model-provider").value) || DEFAULTS.find((item) => item.id === $("model-provider").value);
  if (provider) { $("model-base").value = provider.base_url; $("model-name").value = provider.model; }
  $("model-key").value = "";
  $("model-key-hint").textContent = "更换服务或地址不会沿用其他服务的密钥。请按需输入新密钥。";
  dirty = true;
  updateRunButton();
});
$("model-form").addEventListener("submit", (event) => { event.preventDefault(); void modelAction(false); });
$("model-test").addEventListener("click", () => { if ($("model-form").reportValidity()) void modelAction(true); });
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
