import { requestJson } from "./api.js";
import { publicXhsUrl, ownerFromForm } from "./view-model.js";
import "./research.js";
import "./performance.js";

const $ = (id) => document.getElementById(id);
let displayedOwnerId = null;
let stateGeneration = 0;
let refreshingGeneration = null;
let currentState = null;

function node(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = String(text ?? "");
  if (className) element.className = className;
  return element;
}

function notice(message, error = false) {
  $("notice").textContent = message;
  $("notice").dataset.error = String(error);
  $("notice").hidden = !message;
}

function describeError(error) {
  if (error.status === 403) return "本地访问校验失败，请从扩展重新打开工作台。";
  const detail = error.details?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => `${item.loc?.slice(1).join(".") || "输入"}：${item.msg}`).join("；");
  if (error.name === "AbortError") return "请求超时，请检查本地服务后重试。";
  return error.message || "连接失败，请稍后重试。";
}

function api(path, body) {
  return requestJson(`/creator${path}`, body === undefined ? {} : {
    method: "POST",
    body: JSON.stringify(body),
  });
}

function evidence(items = []) {
  const list = node("ul", "", "evidence");
  for (const item of items) {
    const row = node("li");
    const url = publicXhsUrl(item.url);
    const title = item.title || item.note_id || "关联作品";
    if (url) {
      const link = node("a", title);
      link.href = url; link.target = "_blank"; link.rel = "noopener noreferrer";
      row.append(link);
    } else row.append(node("span", title));
    list.append(row);
  }
  return list;
}

function lines(items = []) {
  const list = node("ul", "", "plain-list");
  for (const item of items) list.append(node("li", item));
  return list;
}

function group(title, entries = []) {
  const section = node("div", "", "group");
  section.append(node("h3", title));
  if (!entries.length) section.append(node("p", "目前证据不足，继续积累作品。", "subtle"));
  for (const entry of entries) {
    const row = node("div");
    const label = { video: "视频", image: "图文", text: "文字", unknown: "形式未知" }[entry.label] || entry.label;
    row.append(node("span", `${label} · ${entry.count} 篇`, "chip"), evidence(entry.evidence));
    section.append(row);
  }
  return section;
}

function suggestions(items = []) {
  const container = node("div");
  for (const item of items) {
    const card = node("article", "", "suggestion");
    card.append(node("h3", item.title), node("p", item.reason), evidence(item.evidence));
    container.append(card);
  }
  return container;
}

function renderProfile(profile, guidance) {
  const target = $("profile-content");
  target.replaceChildren();
  if (!profile?.post_count) {
    target.append(node("p", "还没有自己的作品。打开小红书个人主页、向下浏览笔记，或在下方导入作品数据。", "empty"));
    return;
  }
  target.append(node("p", profile.summary), node("p", `依据已采集的 ${profile.post_count} 篇作品生成，可随新作品修正。`, "subtle"));
  target.append(group("主题与内容方向", profile.topics), group("表达方式", profile.styles), group("内容形式", profile.formats));
  if (guidance?.length) target.append(node("h3", "接下来可以尝试", "group"), suggestions(guidance));
}

function renderAudience(report = {}, coverage = {}) {
  const target = $("audience-content");
  target.replaceChildren();
  const post = report.latest_post;
  if (!post) {
    target.append(node("p", coverage.own_posts ? "已经采集到作品，但尚无可靠的发布时间。打开笔记详情补充时间，或导入带时区的发布时间后，再分析最新稿件。" : "还没有能分析的已发布作品。", "empty"));
    return;
  }
  target.append(evidence([post]));
  target.append(node("p", post.published_at ? `发布时间：${new Date(post.published_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}（北京时间）` : "发布时间未知；暂不能确认这是否是最近发布的一篇。", "subtle"));
  if (coverage.unknown_publication_time) target.append(node("p", `另有 ${coverage.unknown_publication_time} 篇作品时间未知；当前仅展示时间已知的最新一篇。`, "subtle"));
  const audience = report.audience || {};
  const expected = node("div", "", "group");
  expected.append(node("h3", "可能吸引的受众"), node("p", "根据内容主题推测，尚未由真实互动验证。", "subtle"));
  for (const item of audience.expected || []) expected.append(node("h3", item.label), node("p", item.basis, "muted"), evidence(item.evidence));
  if (!audience.expected?.length) expected.append(node("p", "内容证据不足，暂不判断。", "muted"));
  const observed = audience.observed || {};
  const actual = node("div", "", "group");
  actual.append(node("h3", "已经观察到的互动受众"));
  actual.append(node("p", `${observed.interaction_count || 0} 次互动 · ${observed.unique_actors || 0} 个账号 · ${observed.repeat_actors || 0} 个重复互动账号`));
  if (!observed.interaction_count) actual.append(node("p", "还没有这篇稿件的用户级互动记录。打开笔记查看可见评论，或导入可见的点赞、评论记录；作品的点赞总数无法替代用户明细。", "empty"));
  if (observed.actors?.length) {
    const details = node("details");
    details.append(node("summary", "查看互动账号与公开自述"));
    for (const actor of observed.actors) {
      const row = node("div", "", "group");
      const name = node("strong", actor.display_name || actor.actor_id);
      row.append(name, node("p", `这篇互动 ${actor.interaction_count} 次 · 已在你的 ${actor.interacted_post_count} 篇稿件中出现`, "subtle"));
      row.append(node("p", actor.self_description || "尚未采集公开自述。", "muted"));
      details.append(row);
    }
    actual.append(details);
  }
  for (const need of observed.needs || []) actual.append(node("p", `${need.label} · ${need.count} 条线索`, "muted"), evidence(need.evidence));
  if (observed.hours?.length) actual.append(node("p", `已知互动时段（北京时间）：${observed.hours.map((item) => `${item.hour} 时 ${item.count} 次`).join("、")}`, "subtle"));
  if (observed.unknown_time_count) actual.append(node("p", `${observed.unknown_time_count} 条互动没有可核实的发生时间，未计入时段分析。`, "subtle"));
  actual.append(lines(audience.limitations));
  target.append(expected, actual);
}

function render(data) {
  currentState = data;
  const owner = data.owner;
  const ownerId = owner?.creator_id || "";
  const ownerChanged = displayedOwnerId !== null && displayedOwnerId !== ownerId;
  if (ownerChanged) {
    window.dispatchEvent(new CustomEvent("rnc:owner-change"));
    $("draft-result").replaceChildren(node("p", "账号已切换。草稿仍保留，请重新分析以使用当前账号的作品与受众证据。", "empty"));
  }
  $("account-title").textContent = owner ? `${owner.display_name || "我的账号"} · 创作档案` : "连接你的小红书账号";
  if (displayedOwnerId !== ownerId) {
    for (const [id, key] of [["profile-url", "profile_url"], ["display-name", "display_name"], ["bio", "bio"], ["goal", "goal"]]) $(id).value = owner?.[key] || "";
    $("setup-details").open = !owner;
  }
  displayedOwnerId = ownerId;
  window.dispatchEvent(new CustomEvent("rnc:state", { detail: { owner } }));
  const coverage = data.coverage || {};
  $("coverage").replaceChildren(...[["own_posts", "自己的作品"], ["peers", "已采集其他博主"], ["peer_posts", "其他博主作品"], ["interactions", "可见互动记录"]].map(([key, title]) => {
    const item = node("div", "", "metric"); item.append(node("strong", coverage[key] || 0), node("span", title)); return item;
  }));
  const report = data.report || {};
  renderProfile(report.profile, report.guidance);
  renderAudience(report, coverage);
  $("limitations").replaceChildren(lines(report.limitations));
  $("connection").textContent = "已连接本地服务";
}

async function refresh({ quiet = false } = {}) {
  const generation = stateGeneration;
  if (refreshingGeneration === generation) return;
  refreshingGeneration = generation;
  $("refresh").disabled = true;
  try {
    const data = await api("/state");
    if (generation !== stateGeneration) return false;
    render(data); return true;
  }
  catch (error) {
    if (generation === stateGeneration) { $("connection").textContent = "连接待恢复"; if (!quiet) notice(describeError(error), true); }
    return false;
  }
  finally { if (refreshingGeneration === generation) { refreshingGeneration = null; $("refresh").disabled = false; } }
}

function submit(formId, handler) {
  $(formId).addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.currentTarget.querySelector("button[type=submit]");
    button.disabled = true;
    notice("");
    try { await handler(); } catch (error) { notice(describeError(error), true); }
    finally { button.disabled = false; }
  });
}

submit("setup-form", async () => {
  const payload = ownerFromForm({ profileUrl: $("profile-url").value, displayName: $("display-name").value, bio: $("bio").value, goal: $("goal").value });
  const data = await api("/setup", payload);
  // The setup response is authoritative; reads started before it are obsolete.
  stateGeneration += 1;
  refreshingGeneration = null;
  $("refresh").disabled = false;
  render(data);
  notice("账号已保存。请在已安装插件的浏览器中打开自己的主页与历史笔记，采集后这里会更新。");
});
submit("draft-form", async () => {
  const ownerId = displayedOwnerId;
  $("draft-result").replaceChildren(node("p", "正在对照作品与受众证据…", "empty"));
  try {
    const result = await api("/draft", { title: $("draft-title").value, body: $("draft-body").value });
    if (ownerId !== displayedOwnerId) return;
    $("draft-result").replaceChildren(node("h3", "与当前定位的关系"), node("p", result.alignment), node("p", `可能吸引：${(result.expected_audience || []).join("、") || "证据不足"}`, "muted"), suggestions(result.suggestions), node("h3", "参考作品"), evidence(result.references), lines(result.limitations));
  } catch (error) {
    if (ownerId !== displayedOwnerId) return;
    $("draft-result").replaceChildren(node("p", "分析未完成，草稿仍保留，请重试。", "empty"));
    throw error;
  }
});
submit("import-form", async () => {
  const file = $("import-file").files[0];
  if (!file) throw new Error("请选择 JSON 文件。");
  if (file.size > 5 * 1024 * 1024) throw new Error("单次导入请控制在 5 MB 内，较多数据可分批导入。");
  let payload;
  try { payload = JSON.parse(await file.text()); } catch { throw new Error("文件不是有效的 JSON。"); }
  await api("/ingest", payload);
  if (await refresh()) notice("数据已导入，分析已更新。");
});
$("refresh").addEventListener("click", () => { notice(""); void refresh(); });
// Poll only while this workspace is visible. This also picks up newly viewed
// notes without requiring an expensive analysis job or a page reload.
setInterval(() => { if (!document.hidden) void refresh({ quiet: true }); }, 15000);
void refresh();
