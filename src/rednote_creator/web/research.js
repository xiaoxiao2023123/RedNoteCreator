import { requestJson } from "./api.js";
import { publicXhsUrl } from "./view-model.js";
import { isLegacyReport, savedModelSelection, modelRequest } from "./research-view-model.js";

const $ = (id) => document.getElementById(id);
const DEFAULTS = [
  { id: "deepseek", label: "DeepSeek", base_url: "https://api.deepseek.com" },
  { id: "openai_compatible", label: "OpenAI 兼容服务", base_url: "https://api.openai.com/v1" },
  { id: "ollama", label: "本地 Ollama", base_url: "http://localhost:11434/v1" },
];
let settings = null;
let research = null;
let dirty = false;
let loadingGeneration = null;
let submitting = false;
let renderedJob = "";
let ownerGeneration = 0;
let currentOwnerId;
let currentCatalog = [];
let modelBusy = true;
let discovering = false;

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
function sampleExplanation(sample) {
  const reason = sample.sample_reason || (sample.role === "peer" ? "近期活跃同行正文对照" : "未提供");
  const group = sample.title_group ? ` · 标题分组：${sample.title_group}` : sample.role === "own" ? " · 标题分组：未提供" : "";
  return `选中理由：${reason}${group}`;
}
function publicationTime(value) {
  if (!value) return "日期未知";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "日期未知";
  if (/^\d{4}-\d{2}-\d{2}$/.test(String(value))) return String(value);
  return date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}
function renderCorePositioning(core, data = {}) {
  const status = core?.status || "missing";
  const positioning = core?.positioning || {};
  const publication = core?.publication || {};
  const sources = rows(core?.sources);
  $("creator-positioning-status").textContent = ({ ready: "当前定位", outdated: "历史定位 · 待更新", missing: "尚未生成定位" })[status] || "定位状态待核实";
  $("creator-positioning-summary").textContent = positioning.summary || (data.ready ? "正文已准备，可以生成你的核心定位。" : "还没有可用的模型定位，需要先补齐自己的作品正文。");
  $("creator-positioning-note").textContent = status === "outdated"
    ? `以下保留此前模型对你作品的理解，尚未分析当前新增样本，不能当作最新定位。${data.ready ? "可在模型设置中点击重新分析。" : "当前还需补读，进度见模型设置中的定位样本。"}`
    : status === "ready" ? "这份定位来自已读作品正文，是对已采集样本的综合理解，不代表全部历史。"
      : data.message || "完成模型配置和正文准备后生成定位，再据此寻找相似创作者。";
  const facets = $("creator-positioning-facets"); facets.replaceChildren();
  for (const [key, title] of [["identity", "创作者身份"], ["mainline", "内容主线"], ["expression_style", "表达方式"], ["readers", "主要服务谁"], ["distinctive_value", "独特价值"]]) {
    const item = node("div"); item.append(node("dt", title), node("dd", positioning[key] || (status === "outdated" ? "旧报告未提供，更新后补充" : "等待正文分析"))); facets.append(item);
  }
  const published = $("creator-positioning-publication"); published.replaceChildren();
  const dateRange = publication.earliest_published_at && publication.latest_published_at ? `${publicationTime(publication.earliest_published_at)} — ${publicationTime(publication.latest_published_at)}` : "尚未取得可靠日期";
  published.append(labeled("定位样本发稿范围", dateRange), labeled("最新发稿时间", publicationTime(publication.latest_published_at)), node("p", `${publication.scope || "定位证据作品"} · ${publication.known_date_count || 0} / ${publication.post_count ?? sources.length} 篇日期已知${publication.unknown_date_count ? `，${publication.unknown_date_count} 篇未知` : ""}。日期按北京时间显示；未知日期不从标题猜测。`, "subtle"));
  $("creator-positioning-generated").textContent = `报告生成时间：${core?.generated_at ? publicationTime(core.generated_at) : status === "missing" ? "尚未生成" : "未提供"}${core?.model ? ` · 模型：${modelLabel(core.model)}` : ""}。生成时间与发稿时间是两回事。`;
  $("creator-positioning-evidence-title").textContent = `定位依据：${sources.length} 篇作品与每篇发稿时间`;
  const evidence = $("creator-positioning-evidence-content"); evidence.replaceChildren();
  for (const source of sources) {
    const card = node("article"); const title = node("p"); title.append(sourceLink(source)); card.append(title, labeled("发稿时间", publicationTime(source.published_at), "subtle"));
    for (const reference of rows(positioning.evidence).filter((item) => item.source_id === source.source_id)) if (reference.quote) card.append(node("blockquote", reference.quote));
    evidence.append(card);
  }
  if (!sources.length) evidence.append(node("p", "尚无这份定位可核验的作品日期记录，旧报告也不会用当前采集数据回填。", "subtle"));
  renderPeerStudy(core, data.peer_study);
}
function renderPeerStudy(core, study) {
  const busy = ["searching", "ranking", "reading", "reviewing", "collecting", "reading_recent", "explaining"].includes(study?.status);
  const button = $("creator-positioning-discover");
  button.disabled = discovering || busy || core?.status !== "ready" || core.discovery?.status !== "ready";
  button.textContent = study?.status === "complete" ? "重新搜索并分析"
    : study?.status === "needs_review" ? "补读正文并复核"
    : study?.candidates?.length && !busy ? "更新公开表现解读" : "用模型找相似账号";
  if (!discovering) message("creator-positioning-feedback", study?.message
    || (core?.status === "ready" ? "已有搜索结果会优先用来分析。" : "先生成核心定位，再找相似账号。"), study?.status === "failed");
  const target = $("peer-content");
  target.replaceChildren();
  for (const candidate of rows(study?.candidates)) {
    const card = node("article", "", "research-work");
    const name = node("h3", `${candidate.rank}. ${candidate.display_name}`);
    const url = publicXhsUrl(candidate.profile_url);
    if (url) { const link = node("a", name.textContent); link.href = url; link.target = "_blank"; link.rel = "noopener noreferrer"; name.replaceChildren(link); }
    card.append(name, node("p", candidate.reason));
    const notes = node("ul", "", "plain-list");
    for (const source of rows(candidate.sources)) {
      const row = node("li");
      row.append(sourceLink(source));
      if (source.quote) row.append(node("blockquote", source.quote));
      notes.append(row);
    }
    card.append(notes);
    target.append(card);
  }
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
    card.append(node("h3", item.action), node("p", item.reason));
    if (item.benefit) card.append(labeled("预期收益", item.benefit));
    if (item.validation) card.append(labeled("如何验证", item.validation));
    card.append(citations(item.evidence, sources));
    container.append(card);
  }
  return container;
}
function block(title) {
  const section = node("section", "", "group");
  section.append(node("h3", title));
  return section;
}

function disclosure(title) {
  const section = node("details", "", "group");
  section.append(node("summary", title));
  return section;
}
function evidenceDetails(items, sources, title = "查看原文依据") {
  const section = disclosure(title);
  section.append(citations(items, sources));
  return section;
}
function labeled(label, text, className = "") {
  const paragraph = node("p", "", className);
  paragraph.append(node("strong", `${label}：`), node("span", text || "未提供"));
  return paragraph;
}
function peerName(peer, sources) {
  const evidence = rows(peer.selection_evidence).find((item) => sources.get(item.source_id)?.role === "peer") || rows(peer.learn).flatMap((item) => rows(item.evidence))[0];
  return sources.get(evidence?.source_id)?.creator_name || peer.creator_id;
}
function peerCard(peer, sources) {
  const relations = { same_position: "定位相近", writing_reference: "仅作写法参照", not_comparable: "不宜直接比较" };
  const card = node("article", "", "research-work");
  card.append(node("h4", peerName(peer, sources)), node("span", relations[peer.relation] || "可比范围待核实", "chip"), labeled(peer.relation === "not_comparable" ? "未入选原因" : "入选理由", peer.selection_reason), node("p", peer.summary));
  const detail = disclosure("查看共同点、差异与原文依据");
  detail.append(node("h4", "与你的共同点"), list(peer.similarities), node("h4", "与你的区别"), list(peer.differences), citations(peer.selection_evidence, sources), node("h4", "可以借鉴的做法"), actions(peer.learn, sources), labeled("信息来源线索", peer.sources || "未提供可核实的来源", "muted"));
  card.append(detail);
  return card;
}
function revisionCard(revision, sources, index) {
  const card = node("article", "", "research-work research-revision");
  const source = sources.get(revision.source_id);
  card.append(node("h4", `最近第 ${index + 1} 篇`), sourceLink(source), labeled("发稿时间", publicationTime(source?.published_at), "subtle"), node("p", revision.diagnosis));
  for (const [number, change] of rows(revision.changes).entries()) {
    const action = node("article", "", "suggestion research-change");
    action.append(node("h4", `${number + 1}. ${change.action}`), labeled("为什么改", change.reason));
    const peer = change.peer_example;
    if (peer) {
      const peerSource = sources.get(peer.source_id);
      action.append(labeled("同行怎么做", `${peerSource?.creator_name || peer.creator_id}：${peer.practice}`), labeled("这样做的优势", peer.advantage), evidenceDetails([peer], sources, "查看同行原文与作品"));
    } else action.append(node("p", "同行参照：本次没有合适的同行原文依据，以下建议只依据自己的稿件。", "muted"));
    action.append(labeled("对这篇的预期收益", change.benefit), labeled("如何验证", change.validation), evidenceDetails(change.evidence, sources, "查看本篇诊断依据"));
    card.append(action);
  }
  const draft = disclosure("展开改写参考与发布实验");
  draft.append(node("p", "以下改写为建议稿，不代表已经发生的真实经历；涉及个人经历或成果的内容，请核实并替换后使用。", "muted"));
  draft.append(node("h4", "标题备选"), list(revision.title_options), node("h4", "开头建议稿"), node("p", revision.opening, "rewrite-text"), node("h4", "内容提纲"), list(revision.outline), node("h4", "结尾建议稿"), node("p", revision.closing, "rewrite-text"));
  draft.append(node("h4", "受众假设与验证"), node("p", "以下是基于作品内容的受众假设，需用实际浏览和互动反馈验证。", "muted"));
  for (const item of rows(revision.audience)) draft.append(node("h4", item.segment), node("p", item.reason), labeled("发布后验证", item.validation, "muted"));
  draft.append(node("h4", "下一次发布的小实验"), node("p", revision.experiment));
  card.append(draft);
  return card;
}
function clearReport(text) {
  for (const id of ["research-report", "research-peer-report"]) $(id).replaceChildren(node("p", text, "empty"));
}
function renderReport(report, job, currentVersion) {
  const output = $("research-report");
  const peerOutput = $("research-peer-report");
  output.replaceChildren(); peerOutput.replaceChildren();
  if (isLegacyReport(report, job, currentVersion)) {
    output.append(node("h3", "旧版报告，需要重新生成"), node("p", "这份报告使用旧版分析约束，不能直接当作当前版本的定位和改稿结果。点击“重新分析”生成新版；查看此页不会重新调用模型。", "muted"));
    peerOutput.append(node("p", "此前同行判断来自旧版报告，更新核心定位后再核对，不当作当前推荐。", "muted"));
    return;
  }
  if (report.partial === true) {
    for (const [container, title] of [[peerOutput, "同行比较未通过校验"], [output, "改稿建议未通过校验"]]) {
      const retry = node("a", "前往模型设置，手动重试分析", "text-link"); retry.href = "#model-settings";
      container.append(node("h3", title), node("p", "核心定位已单独通过校验并保存在创作档案。本次同行比较与改稿的引用或结果结构未通过校验，暂不展示这些结论。", "muted"), retry, node("p", "重试会再次调用所选模型，可能产生费用；刷新页面不会自动重试。", "subtle"));
      if (rows(report.limitations).length) container.append(list(report.limitations));
    }
    return;
  }
  // URLs come only from the server's source manifest, never from model prose.
  const sources = new Map(rows(report.sources).map((source) => [source.source_id, source]));
  const usage = report.usage || job.usage || {};
  const generated = report.generated_at ? new Date(report.generated_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" }) : "时间未提供";
  output.append(node("p", `本次报告：${modelLabel(report.model || job.model || "")} · 报告生成时间：${generated}${usage.total_tokens != null ? ` · ${usage.total_tokens} tokens` : ""}`, "subtle"));
  const ownCount = [...sources.values()].filter((source) => source.role === "own").length;
  output.append(node("p", `依据自己 ${ownCount} 篇、同行 ${sources.size - ownCount} 篇已采集作品的标题和可用正文；不含图片、音视频，也不代表全部历史。切换样本不会改写已有报告。`, "subtle"));

  const peers = block("这些同行为什么入选");
  peers.classList.add("research-peers");
  peers.append(node("p", "依据正文比较创作者身份、表达形式和读者需求；历史候选未必来自当前检索计划。仅有共同话题，不代表定位相近。", "subtle"));
  const comparable = rows(report.peers).filter((peer) => ["same_position", "writing_reference"].includes(peer.relation));
  const excluded = rows(report.peers).filter((peer) => !comparable.includes(peer));
  if (!comparable.length) peers.append(node("p", "本次尚未找到适合对照的同行；已有候选不等于推荐账号。", "muted"));
  else if (!comparable.some((peer) => peer.relation === "same_position")) peers.append(node("p", "本次尚未找到定位相近的账号，以下仅作写法参照。", "muted"));
  for (const peer of comparable) peers.append(peerCard(peer, sources));
  if (excluded.length) {
    const rejected = disclosure(`未入选的候选及原因（${excluded.length}）`);
    rejected.classList.add("research-excluded-peers");
    for (const peer of excluded) rejected.append(peerCard(peer, sources));
    peers.append(rejected);
  }
  peerOutput.append(peers);

  const revisions = node("div", "", "group");
  const latest = rows(report.revisions);
  revisions.append(node("p", `已采集且发布时间可靠的最近 ${latest.length} 篇，每篇最多三条建议。`, "subtle"));
  if (!latest.length) revisions.append(node("p", "尚无可确认发布时间的最近稿件，补充正文和日期后再生成改稿建议。", "muted"));
  for (const [index, revision] of latest.entries()) revisions.append(revisionCard(revision, sources, index));
  output.append(revisions);

  if (rows(report.own_content).length) {
    const own = disclosure("展开逐篇阅读依据");
    own.classList.add("research-own-evidence");
    for (const item of report.own_content) {
      const card = node("article", "", "research-work");
      card.append(sourceLink(sources.get(item.source_id)), labeled("核心观点", item.main_point), labeled("内容结构", item.structure), labeled("可保留", item.strength), labeled("可改进", item.weakness));
      own.append(card);
    }
    output.append(own);
  }
  if (report.title_overview) {
    const overview = disclosure("本报告冻结的标题分组选样范围");
    overview.append(node("p", "这是生成这份报告时的选样摘要，不会随当前选样变化。标题只帮助选样，定位结论以报告引用的正文为依据。", "subtle"), titleOverviewContent(report.title_overview)); output.append(overview);
  }
  const limits = disclosure("报告范围与全部来源");
  limits.append(list(report.limitations), node("h4", `引用的 ${sources.size} 篇来源作品`));
  for (const source of sources.values()) {
    const row = node("p"); row.append(node("span", `${source.role === "own" ? "自己" : "同行"} · ${source.creator_name || ""} · `), sourceLink(source));
    row.append(node("small", ` · 发稿时间：${publicationTime(source.published_at)} · ${sampleExplanation(source)}`));
    limits.append(row);
  }
  output.append(limits);
}

function modelLabel(id) {
  return currentCatalog.find((item) => item.id === id)?.name
    || rows(settings?.models_catalog).find((item) => item.id === id)?.name
    || ({ "deepseek-flash": "DeepSeek-V4.1-Flash", "deepseek-v4-pro": "DeepSeek-V4-Pro" }[id])
    || id;
}
function renderAutomation(automation = research?.automation || settings?.automation) {
  const status = automation?.status || "off";
  if (status === "complete" && research?.job?.report?.partial === true) {
    message("automation-status", "核心定位已生成，同行比较与改稿未通过校验，待手动重试。刷新不会自动再次调用模型。");
    return;
  }
  const labels = { off: "尚未启用首轮自动分析", waiting_account: "等待连接账号", preparing: "正在准备少量样本", waiting_evidence: "等待正文采集", waiting_model: "等待其他分析完成，之后会自动继续", dispatching: "正在提交首轮分析", running: "模型正在分析", complete: "首轮分析已完成", failed: "自动分析失败，需要手动重试" };
  message("automation-status", `${labels[status] || "正在检查分析进度"}${automation?.message ? `：${automation.message}` : ""}`, status === "failed");
}
function updateRunButton() {
  const automation = research?.automation || settings?.automation;
  const waitingModel = automation?.status === "waiting_model";
  const running = research?.job?.status === "running" || ["dispatching", "running"].includes(automation?.status);
  const firstRoundPending = ["waiting_account", "preparing", "waiting_evidence"].includes(automation?.status) && !research?.job;
  $("research-run").hidden = !settings?.configured || firstRoundPending;
  $("research-run").disabled = modelBusy || submitting || waitingModel || running || !research?.ready || !settings?.configured || dirty;
  $("research-run").textContent = waitingModel ? "等待其他分析完成" : running ? "模型分析进行中" : research?.job?.status === "failed" || research?.job?.report?.partial === true || automation?.status === "failed" ? "手动重试分析" : "重新分析";
  const destination = settings?.settings_saved ? modelLabel(settings.model) : "你明确选择并保存的模型服务";
  $("research-disclosure").textContent = `首轮分析会将所选作品的标题、正文、作者信息、创作方向与历史标题分组摘要（最多 12 组代表标题及数量）发送至 ${destination}，可能产生服务商费用。刷新页面不会重复调用模型；失败后需手动重试。${dirty ? "当前编辑尚未保存。" : ""}`;
}

function titleOverviewContent(overview) {
  const content = node("div");
  if (!overview) { content.append(node("p", "尚未提供标题分组摘要。", "subtle")); return content; }
  content.append(node("p", `已见 ${overview.observed_title_count || 0} 个标题，来自 ${overview.total_post_count || 0} 篇已采集作品；分成 ${overview.group_count || 0} 个规则组，当前展示 ${overview.shown_group_count ?? rows(overview.groups).length} 组。`, "subtle"));
  for (const group of rows(overview.groups)) {
    const row = node("div", "", "group");
    row.append(node("strong", `${group.label || "未命名分组"} · ${group.count || 0} 篇 · 本次选中 ${group.selected_count || 0} 篇`), list(group.representative_titles)); content.append(row);
  }
  if (overview.truncated) content.append(node("p", `摘要另省略 ${overview.omitted_group_count || 0} 组、${overview.omitted_title_count || 0} 个标题；未展示不代表不存在。`, "subtle"));
  for (const limitation of rows(overview.limitations)) content.append(node("p", limitation, "subtle"));
  return content;
}
function renderSampling(data) {
  const c = data.coverage || {}; const sample = rows(data.sample);
  const own = sample.filter((item) => item.role === "own");
  const bodies = sample.filter((item) => item.has_body).length;
  const targets = new Set(rows(data.revision_source_ids));
  const revisions = own.filter((item) => targets.has(item.source_id));
  $("research-sampling-plan").textContent = data.strategy === "recent"
    ? "定位只选已知日期的最近最多 5 篇；日期不足时明确保留缺口，不把未知日期当成最近。同行最多 2 人各 2 篇，合计最多 9 篇。改稿仍限最近两篇。"
    : "定位以真实最近 5 篇为基础，再从标题分组补最多 2 篇历史代表，自己最多 7 篇；日期不足时可补未知日期的定位样本，但不称为最近发稿。同行最多 2 人各 2 篇，合计最多 11 篇。只使用已采集作品，不代表全部历史。";
  $("research-coverage").textContent = `定位样本：自己的 ${c.own_posts ?? own.length} 篇（${c.own_bodies ?? own.filter((item) => item.has_body).length} 篇有正文），${c.peer_creators || 0} 位同行的 ${c.peer_posts || 0} 篇（${c.peer_bodies || 0} 篇有正文）。本次选中 ${sample.length} 篇，其中 ${bodies} 篇有正文。自己的样本已补读 ${c.own_details ?? own.filter((item) => item.detail_read).length} / ${own.length} 篇，至少需要 ${c.own_required_bodies ?? Math.min(5, own.length)} 篇可用正文。`;
  const target = $("research-revision-targets"); target.replaceChildren(node("h3", `改稿目标：${revisions.length} 篇`), node("p", "定位使用上方较广的作品样本；改稿只处理已采集且发布时间可靠的最近两篇，每篇最多三条建议。", "subtle"));
  if (!revisions.length) target.append(node("p", "尚未确定有可靠发布时间的改稿目标，未知日期作品不会冒充最近发稿。", "subtle"));
  for (const revision of revisions) { const row = node("p"); row.append(sourceLink(revision), node("span", revision.has_body ? " · 正文已取得" : " · 正文待补读", "subtle")); target.append(row); }
  const overview = data.title_overview;
  $("research-title-groups-summary").textContent = overview ? `标题分组覆盖：已见 ${overview.observed_title_count || 0} 个标题、${overview.group_count || 0} 个规则组` : "标题分组覆盖";
  $("research-title-groups-content").replaceChildren(titleOverviewContent(overview));
  $("research-sample-list").replaceChildren(...sample.map((item) => {
    const row = node("div", "", "sample-row");
    row.append(node("span", item.role === "own" ? "定位：自己" : "对照：同行", "chip"), sourceLink(item), node("span", item.has_body ? "已有正文" : item.detail_read ? "详情已读，未取得正文" : "缺正文，待补读", item.has_body ? "subtle" : "error-text"));
    if (targets.has(item.source_id)) row.append(node("span", "也是改稿目标", "chip"));
    row.append(node("small", sampleExplanation(item), "subtle"));
    return row;
  }));
  if (!sample.length) $("research-sample-list").append(node("p", "尚未选出可用作品。先采集自己的历史笔记和同行候选。", "empty"));
}

function renderResearch(data) {
  if (currentOwnerId !== undefined && data.owner_id !== undefined && data.owner_id !== currentOwnerId) return;
  research = data;
  renderCorePositioning(data.core_positioning, data);
  $("research-strategy").value = data.strategy || "representative";
  renderSampling(data);
  message("research-ready", data.message || (data.ready ? "正文准备就绪，可以生成报告。" : "正文资料尚不完整，请先补读。"), !data.ready);
  renderAutomation(data.automation);
  const job = data.job;
  if (job?.status === "running") message("research-status", `正在使用 ${modelLabel(job.model)} 阅读所选正文，完成后自动展示。请勿重复提交。`);
  else if (job?.status === "failed") message("research-status", `分析失败：${job.error || "服务未提供具体原因"}`, true);
  else if (job?.status === "complete") {
    let status = isLegacyReport(job.report, job, data.prompt_version) ? "这份缓存报告来自旧版分析，需要手动重新生成新版。" : job.report?.partial === true ? "核心定位已生成，同行比较与改稿未通过校验，待手动重试。可以先使用已验证的核心定位寻找同行；重试可能产生模型费用，刷新不会自动重试。" : job.stale ? "当前定位样本或模型设置已更新，下方仍是上次报告，尚未分析新增样本。补读完成后可手动重新分析；选样本身不会付费调用模型。" : "深度报告已生成。结论基于引用作品，受众假设仍需实际反馈验证。";
    if (!data.ready) status += " 当前定位正文尚未齐备，请展开‘定位样本、改稿目标与补读进度’补读所选作品。";
    message("research-status", status);
  }
  const key = job ? `${job.id}:${job.status}:${data.prompt_version || ""}:${job.report?.prompt_version || job.prompt_version || ""}:${Boolean(job.report?.legacy_format)}:${Boolean(job.report?.partial)}` : `none:${data.automation?.status || "off"}`;
  if (key !== renderedJob) {
    renderedJob = key;
    if (!job) message("research-status", "当前账号与样本尚未生成深度报告。");
    if (job?.status === "complete" && job.report) renderReport(job.report, job, data.prompt_version);
    else clearReport(job?.status === "running" ? "正在生成新的正文分析报告…" : job?.status === "failed" ? "本次未生成报告，请在模型设置中处理错误后重试。" : "尚未生成深度报告。请先完成模型配置与正文准备。");
  }
  updateRunButton();
}

async function refreshResearch() {
  const generation = ownerGeneration;
  if (loadingGeneration === generation) return;
  loadingGeneration = generation;
  try { const data = await api("research-state"); if (generation === ownerGeneration) renderResearch(data); }
  catch (error) { if (generation === ownerGeneration) message("research-status", errorText(error), true); }
  finally { if (loadingGeneration === generation) loadingGeneration = null; }
}
function normalizedBase(value) { return String(value || "").trim().replace(/\/+$/, ""); }
function hasReusableKey() {
  return Boolean(settings?.settings_saved && settings?.has_api_key && settings.provider === $("model-provider").value
    && normalizedBase(settings.base_url) === normalizedBase($("model-base").value));
}
function syncProviderForm() {
  const provider = $("model-provider").value;
  $("model-base-field").hidden = !provider || provider === "deepseek";
  $("model-base").required = Boolean(provider && provider !== "deepseek");
  $("model-provider").disabled = modelBusy;
  $("model-base").disabled = modelBusy;
  $("model-save").disabled = modelBusy;
  $("model-name").disabled = modelBusy || !provider;
  $("model-key").disabled = modelBusy || !provider;
  $("model-catalog").disabled = modelBusy || !provider;
  $("model-test").disabled = modelBusy || !settings?.configured;
  const saved = hasReusableKey();
  $("model-key").required = Boolean(provider && provider !== "ollama" && !saved);
  $("model-key").placeholder = saved ? "本机已保存；留空沿用" : provider === "ollama" ? "本地 Ollama 可留空" : "填写你自己的 API Key";
  $("model-key-hint").textContent = !provider ? "先选择服务，再填写你自己的 API Key 并选择模型。项目不附带共享密钥。"
    : saved ? "本机已保存；留空沿用。密钥不会回显，输入自己的新密钥可替换。"
    : provider === "ollama" ? "本地 Ollama 通常不需要 API Key。"
      : "请填写你自己的 API Key；项目不附带共享密钥，密钥仅在本机保存。";
}
function populateModels(catalog, selected = "") {
  currentCatalog = rows(catalog).map((item) => typeof item === "string" ? { id: item, name: item } : item).filter((item) => item?.id);
  if (selected && !currentCatalog.some((item) => item.id === selected)) currentCatalog.unshift({ id: selected, name: modelLabel(selected) });
  const placeholder = node("option", "请选择模型"); placeholder.value = "";
  $("model-name").replaceChildren(placeholder, ...currentCatalog.map((item) => { const option = node("option", item.name || item.id); option.value = item.id; return option; }));
  $("model-name").value = selected;
}
function renderSettings(data) {
  settings = data;
  const providers = rows(data.providers).length ? data.providers : DEFAULTS;
  const placeholder = node("option", "请选择模型服务"); placeholder.value = "";
  $("model-provider").replaceChildren(placeholder, ...providers.map((provider) => { const option = node("option", provider.label); option.value = provider.id; return option; }));
  const selection = savedModelSelection(data);
  $("model-provider").value = selection.provider;
  $("model-base").value = selection.base_url;
  populateModels(selection.provider ? data.models_catalog : [], selection.model);
  $("model-key").value = "";
  dirty = false;
  syncProviderForm();
  $("model-settings-summary").textContent = selection.provider ? `${providers.find((provider) => provider.id === selection.provider)?.label || selection.provider} · ${modelLabel(selection.model)} · ${data.has_api_key ? "密钥已保存在本机" : data.configured ? "已配置本地服务" : "待填写自己的 API Key"}` : "选择模型服务与模型";
  message("model-status", data.settings_error || (data.configured ? `已配置 ${modelLabel(data.model)}。${data.has_api_key ? "密钥保留在本机，可直接沿用；也可以修改下方选择或替换密钥。" : "本地服务无需 API Key。"}` : "选择服务、填写自己的 API Key 并明确选择模型后保存。刷新模型列表不会保存配置或发送作品。"), Boolean(data.settings_error));
  renderAutomation(data.automation);
  updateRunButton();
}
function modelPayload(forCatalog = false) {
  return modelRequest({ provider: $("model-provider").value, base_url: $("model-base").value, model: $("model-name").value, api_key: $("model-key").value }, forCatalog);
}
// Keep one model operation in flight so a late response cannot erase newer edits.
async function withModelRequest(request) {
  if (modelBusy) return;
  modelBusy = true;
  syncProviderForm(); updateRunButton();
  try { await request(); }
  catch (error) { message("model-status", errorText(error), true); }
  finally { modelBusy = false; syncProviderForm(); updateRunButton(); }
}
async function saveAndStart() {
  await withModelRequest(async () => {
    const data = await api("model-settings", { ...modelPayload(), auto_analyze: true });
    renderSettings(data);
    const status = data.automation?.status;
    const outcome = status === "complete" && research?.job?.report?.partial === true ? "核心定位已生成，其余分析未通过校验；保存不会自动重试，请点击“手动重试分析”。"
      : status === "complete" ? "该配置的首轮分析已完成；保存不会重复生成，需要更新时请点击“重新分析”。"
      : status === "failed" ? "上一轮分析未完成；保存不会自动重试，请处理报告区的错误后点击“手动重试分析”。"
      : status === "waiting_account" ? "等待连接自己的小红书账号后开始首轮分析。"
      : ["preparing", "waiting_evidence", "waiting_model", "dispatching", "running"].includes(status) ? "首轮流程正在进行，具体进度见报告区，无需重复生成。"
      : "请查看报告区的当前进度。";
    message("model-status", `已保存 ${modelLabel(data.model)}。${outcome}`, status === "failed");
    await refreshResearch();
  });
}
async function refreshCatalog() {
  await withModelRequest(async () => {
    const payload = modelPayload(true);
    message("model-status", "正在读取服务提供的模型列表；不会保存配置或发送作品…");
    const result = await api("model-catalog", payload);
    if ($("model-provider").value !== payload.provider || normalizedBase($("model-base").value) !== normalizedBase(payload.base_url)) return;
    populateModels(result.models, $("model-name").value);
    const balance = rows(result.balance).map((item) => `${item.currency} ${item.total_balance}`).join("、");
    message("model-status", `已读取 ${rows(result.models).length} 个可选模型${balance ? ` · 余额：${balance}` : ""}。当前选择与输入的密钥保持不变。`);
  });
}
async function testSavedConnection() {
  await withModelRequest(async () => {
    const result = await api("model-test", {});
    const balance = rows(result.balance).map((item) => `${item.currency} ${item.total_balance}`).join("、");
    message("model-status", `${result.message || (result.ok ? "连接成功" : "连接失败")}${balance ? ` · 余额：${balance}` : ""}${dirty ? "。测试的是已保存配置；当前编辑尚未保存。" : ""}`, !result.ok);
  });
}
$("model-form").addEventListener("input", () => { dirty = true; syncProviderForm(); updateRunButton(); });
$("model-provider").addEventListener("change", () => {
  const provider = rows(settings?.providers).find((item) => item.id === $("model-provider").value) || DEFAULTS.find((item) => item.id === $("model-provider").value);
  $("model-base").value = provider?.base_url || "";
  populateModels(provider?.id === settings?.provider ? settings.models_catalog : [], "");
  $("model-key").value = "";
  dirty = true; syncProviderForm(); updateRunButton();
});
$("model-form").addEventListener("submit", (event) => { event.preventDefault(); void saveAndStart(); });
$("model-catalog").addEventListener("click", () => {
  if (["model-provider", "model-base", "model-key"].every((id) => $(id).reportValidity())) void refreshCatalog();
});
$("model-test").addEventListener("click", () => { void testSavedConnection(); });
$("creator-positioning-discover").addEventListener("click", async () => {
  const core = research?.core_positioning;
  if (discovering || core?.status !== "ready" || core.discovery?.status !== "ready") return;
  const generation = ownerGeneration;
  discovering = true; renderCorePositioning(core, research);
  message("creator-positioning-feedback", "正在按当前定位安排同行采集…");
  try {
    const result = await api("peer-study", { refresh: research.peer_study?.status === "complete" });
    if (generation !== ownerGeneration) return;
    message("creator-positioning-feedback", result.message || `已安排 ${result.queued || 0} 个采集任务。`);
    await refreshResearch();
  } catch (error) { if (generation === ownerGeneration) message("creator-positioning-feedback", errorText(error), true); }
  finally { if (generation === ownerGeneration) { discovering = false; renderCorePositioning(research?.core_positioning, research || {}); } }
});
$("research-refresh").addEventListener("click", () => { void refreshResearch(); });
$("research-prepare").addEventListener("click", async () => {
  const generation = ownerGeneration;
  $("research-prepare").disabled = true;
  try { const result = await api("research-prepare", {}); if (generation === ownerGeneration) { message("research-status", result.message || `已安排 ${result.queued} 个补读任务。`); await refreshResearch(); } }
  catch (error) { if (generation === ownerGeneration) message("research-status", errorText(error), true); }
  finally { if (generation === ownerGeneration) $("research-prepare").disabled = false; }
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
  catch (error) { if (generation === ownerGeneration) message("research-status", errorText(error), true); }
  finally { if (generation === ownerGeneration) { $("research-strategy").disabled = false; $("research-resample").disabled = false; } }
}
$("research-strategy").addEventListener("change", () => { void selectResearch(); });
$("research-resample").addEventListener("click", () => { void selectResearch(); });
$("research-run").addEventListener("click", async () => {
  submitting = true; updateRunButton();
  message("research-status", "正在提交本次所选正文到已保存的模型服务…");
  const generation = ownerGeneration;
  try { const job = await api("research-run", {}); if (generation === ownerGeneration) renderResearch({ ...research, job }); }
  catch (error) { if (generation === ownerGeneration) message("research-status", errorText(error), true); }
  finally { if (generation === ownerGeneration) { submitting = false; updateRunButton(); } }
});
window.addEventListener("rnc:state", (event) => { currentOwnerId = event.detail?.owner?.creator_id || null; });
window.addEventListener("rnc:owner-change", () => {
  ownerGeneration += 1; research = null; renderedJob = ""; submitting = false; discovering = false;
  renderCorePositioning(null, { message: "账号已切换，正在读取这个账号的定位与发稿时间。" });
  message("creator-positioning-feedback", "");
  $("research-strategy").disabled = false; $("research-resample").disabled = false; $("research-prepare").disabled = false;
  clearReport("账号已切换，正在读取这个账号的样本与报告。");
  $("research-sample-list").replaceChildren();
  message("research-coverage", "正在读取当前账号的样本…");
  $("research-revision-targets").replaceChildren(); $("research-title-groups-content").replaceChildren();
  $("research-title-groups-summary").textContent = "正在读取标题分组覆盖…";
  message("research-ready", "正在检查正文覆盖…");
  updateRunButton(); void refreshResearch();
});
syncProviderForm();
void api("model-settings").then(renderSettings)
  .catch((error) => message("model-status", errorText(error), true))
  .finally(() => { modelBusy = false; syncProviderForm(); updateRunButton(); });
void refreshResearch();
setInterval(() => { if (!document.hidden) void refreshResearch(); }, 5000);
