const assert = require("node:assert/strict");

(async () => {
  const { isLegacyReport, savedModelSelection, modelRequest } = await import("../src/rednote_creator/web/research-view-model.js");
  const defaults = { provider: "deepseek", base_url: "https://api.deepseek.com", model: "deepseek-flash" };
  assert.deepEqual(savedModelSelection({ ...defaults, settings_saved: false }), { provider: "", base_url: "", model: "" });
  assert.deepEqual(savedModelSelection({ ...defaults, settings_saved: true }), defaults);
  assert.deepEqual(savedModelSelection({ ...defaults, settings_saved: false, settings_error: "配置损坏" }), { provider: "", base_url: "", model: "" });
  assert.throws(() => modelRequest({}), /选择模型服务/);
  assert.throws(() => modelRequest({ provider: "deepseek", model: "" }), /明确选择/);
  assert.deepEqual(modelRequest({ provider: "deepseek", base_url: defaults.base_url, model: "", api_key: "fixture-key" }, true), { provider: "deepseek", base_url: defaults.base_url, api_key: "fixture-key" });
  assert.deepEqual(modelRequest({ ...defaults, api_key: " " }), defaults);
  assert.equal(isLegacyReport({ latest: { source_id: "S1" } }), true);
  assert.equal(isLegacyReport({ prompt_version: "6", revisions: [] }), true);
  assert.equal(isLegacyReport({ prompt_version: "4", revisions: [] }, { prompt_version: "8" }), true);
  assert.equal(isLegacyReport({ prompt_version: "8", legacy_format: true }), true);
  assert.equal(isLegacyReport({ prompt_version: "8", revisions: [] }), false);
  assert.equal(isLegacyReport({ revisions: [] }, { prompt_version: "8" }), false);
  assert.equal(isLegacyReport({ prompt_version: "7" }, {}, "8"), true);
  assert.equal(isLegacyReport({ prompt_version: "8" }, {}, "8"), false);
  // Exercise the actual top-level state handlers with deferred responses, without a browser.
  const source = require("node:fs").readFileSync(require("node:path").join(__dirname, "../src/rednote_creator/web/studio.js"), "utf8");
  const elements = new Map();
  const renders = [];
  const pending = [];
  let setup;
  const context = {
    $: (id) => { if (!elements.has(id)) elements.set(id, { value: "", disabled: false }); return elements.get(id); },
    render: (data) => renders.push(data.owner), notice: () => {}, ownerFromForm: () => ({}),
    describeError: (error) => error.message,
    api: (path) => path === "/setup" ? Promise.resolve({ owner: "new-owner" }) : new Promise((resolve) => pending.push(resolve)),
    submit: (_, handler) => { setup = handler; },
  };
  const handlers = source.slice(source.indexOf("async function refresh("), source.indexOf("function submit("))
    + source.slice(source.indexOf('submit("setup-form"'), source.indexOf('submit("draft-form"'));
  require("node:vm").runInNewContext(`let stateGeneration = 0; let refreshingGeneration = null; ${handlers}`, context);
  const oldRead = context.refresh();
  await setup();
  const newRead = context.refresh();
  pending[0]({ owner: "old-owner" });
  assert.equal(await oldRead, false);
  assert.equal(elements.get("refresh").disabled, true); // Old cleanup must not release the new request.
  pending[1]({ owner: "new-owner" });
  assert.equal(await newRead, true);
  assert.deepEqual(renders, ["new-owner", "new-owner"]);
  assert.equal(elements.get("refresh").disabled, false);

  // Model operations lock editable controls until the response or error settles.
  const researchSource = require("node:fs").readFileSync(require("node:path").join(__dirname, "../src/rednote_creator/web/research.js"), "utf8");
  const modelElements = new Map();
  const statuses = [];
  const modelContext = {
    $: (id) => { if (!modelElements.has(id)) modelElements.set(id, { value: "", disabled: false }); return modelElements.get(id); },
    settings: { configured: true }, hasReusableKey: () => true, updateRunButton: () => {},
    message: (_, text) => statuses.push(text), errorText: (error) => error.message,
  };
  modelContext.$("model-provider").value = "deepseek";
  modelContext.$("model-key").value = "fixture-unsaved-key";
  const modelHandlers = researchSource.slice(researchSource.indexOf("function syncProviderForm("), researchSource.indexOf("function populateModels("))
    + researchSource.slice(researchSource.indexOf("async function withModelRequest("), researchSource.indexOf("async function saveAndStart("));
  require("node:vm").runInNewContext(`let modelBusy = false; ${modelHandlers}`, modelContext);
  let finishModel;
  const modelRead = modelContext.withModelRequest(() => new Promise((resolve) => { finishModel = resolve; }));
  for (const id of ["model-provider", "model-name", "model-key", "model-save", "model-catalog", "model-test"]) assert.equal(modelElements.get(id).disabled, true);
  let duplicateCalls = 0;
  await modelContext.withModelRequest(() => { duplicateCalls++; });
  assert.equal(duplicateCalls, 0);
  finishModel(); await modelRead;
  assert.equal(modelElements.get("model-provider").disabled, false);
  await modelContext.withModelRequest(() => Promise.reject(new Error("测试连接失败")));
  assert.equal(statuses.at(-1), "测试连接失败");
  assert.equal(modelElements.get("model-save").disabled, false);
  assert.equal(modelElements.get("model-key").value, "fixture-unsaved-key");

  // A late error from the previous account cannot erase the new account's draft result.
  let draftHandler, rejectDraft;
  const draftRenders = [];
  const draftContext = {
    displayedOwnerId: "old-owner",
    $: () => ({ value: "fixture", replaceChildren: (...value) => draftRenders.push(value) }),
    node: (_, text) => text, submit: (_, handler) => { draftHandler = handler; },
    api: () => new Promise((_, reject) => { rejectDraft = reject; }),
  };
  require("node:vm").runInNewContext(source.slice(source.indexOf('submit("draft-form"'), source.indexOf('submit("import-form"')), draftContext);
  const draftRead = draftHandler();
  draftContext.displayedOwnerId = "new-owner";
  rejectDraft(new Error("旧账号请求失败"));
  await draftRead;
  assert.equal(draftRenders.length, 1);
  // Core positioning is independently rendered, even when the latest report is legacy.
  const html = require("node:fs").readFileSync(require("node:path").join(__dirname, "../src/rednote_creator/web/index.html"), "utf8");
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]);
  assert.equal(new Set(ids).size, ids.length);
  const sectionIds = [...html.matchAll(/^    <section class="panel" id="([^"]+)"/gm)].map((match) => match[1]);
  assert.deepEqual(sectionIds.slice(0, 5), ["account", "model-settings", "similar-creators", "recent-revisions", "performance"]);
  assert.equal(ids.filter((id) => id === "creator-positioning").length, 1);
  assert.equal(ids.includes("discover"), false);
  const element = (tag = "div", text = "") => ({
    tag, children: [], _text: String(text ?? ""), disabled: false,
    set textContent(value) { this._text = String(value ?? ""); this.children = []; },
    get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); },
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this._text = ""; this.children = children; },
  });
  const positioningElements = new Map();
  const positioningContext = {
    $: (id) => { if (!positioningElements.has(id)) positioningElements.set(id, element()); return positioningElements.get(id); },
    rows: (items) => Array.isArray(items) ? items : [], node: element,
    labeled: (label, value) => element("p", `${label}：${value}`),
    sourceLink: (value) => element("span", value.title), modelLabel: (value) => value, discovering: false,
    publicXhsUrl: () => "", message: () => {},
  };
  require("node:vm").runInNewContext(researchSource.slice(researchSource.indexOf("function publicationTime("), researchSource.indexOf("function citations(")), positioningContext);
  const renderCore = positioningContext.renderCorePositioning;
  renderCore(null, { message: "需要补正文" });
  assert.equal(positioningContext.$("creator-positioning-status").textContent, "尚未生成定位");
  assert.equal(positioningContext.$("creator-positioning-discover").disabled, true);
  assert.match(positioningContext.$("creator-positioning-note").textContent, /需要补正文/);
  const core = {
    status: "outdated", positioning: { summary: "历史日记定位", identity: "个人创作者" },
    publication: { post_count: 1, known_date_count: 0, unknown_date_count: 1 },
    sources: [{ source_id: "own:1", title: "旧版依据", published_at: null }],
    generated_at: "2026-12-02T04:00:00Z", discovery: { status: "waiting_positioning", queries: [] },
  };
  renderCore(core, { ready: false, sample: [{ published_at: "2026-11-25T08:00:00Z" }] });
  assert.equal(positioningContext.$("creator-positioning-summary").textContent, "历史日记定位");
  assert.match(positioningContext.$("creator-positioning-facets").textContent, /旧报告未提供/);
  assert.match(positioningContext.$("creator-positioning-evidence-content").textContent, /发稿时间：日期未知/);
  assert.doesNotMatch(positioningContext.$("creator-positioning-publication").textContent, /11[\/-]25/);
  core.status = "ready"; core.positioning.expression_style = "第一人称日记";
  core.publication.earliest_published_at = "2026-11-01T08:00:00Z";
  core.publication.latest_published_at = "2026-11-25T08:00:00Z";
  core.discovery = { status: "ready", queries: [{ keyword: "工程师日记", reason: "匹配表达方式" }] };
  renderCore(core);
  assert.equal(positioningContext.$("creator-positioning-discover").disabled, false);
  assert.match(positioningContext.$("creator-positioning-facets").textContent, /表达方式第一人称日记/);
  assert.match(positioningContext.$("creator-positioning-generated").textContent, /报告生成时间：2026\/12\/2/);
  assert.match(positioningContext.$("creator-positioning-publication").textContent, /最新发稿时间：2026\/11\/25/);
  renderCore(core, { peer_study: { status: "complete", candidates: [{ rank: 1, display_name: "模型同行", reason: "第一人称记录", sources: [] }] } });
  assert.match(positioningContext.$("peer-content").textContent, /模型同行.*第一人称记录/);
  assert.equal(ids.includes("task-details"), false);
  positioningContext.discovering = true; renderCore(core);
  assert.equal(positioningContext.$("creator-positioning-discover").disabled, true);
  renderCore(null, { message: "已切换账号" });
  assert.equal(positioningContext.$("peer-content").textContent, "");
  assert.doesNotMatch(positioningContext.$("creator-positioning-evidence-content").textContent, /旧版依据/);
  assert.equal(positioningContext.publicationTime("invalid-date"), "日期未知");
  assert.equal(positioningContext.publicationTime("2026-11-25"), "2026-11-25");
  // Partial results preserve core positioning while withholding unvalidated peer/revision output.
  const partialElements = new Map();
  const partialContext = {
    $: (id) => { if (!partialElements.has(id)) partialElements.set(id, element()); return partialElements.get(id); },
    rows: positioningContext.rows, node: element, isLegacyReport,
    list: (items) => element("ul", items.join(" ")),
  };
  require("node:vm").runInNewContext(researchSource.slice(researchSource.indexOf("function renderReport("), researchSource.indexOf("function modelLabel(")), partialContext);
  partialContext.renderReport({ prompt_version: "8", partial: true, peers: [], revisions: [], limitations: ["同行引用需要重新生成后校验"] }, { status: "complete" }, "8");
  for (const id of ["research-peer-report", "research-report"]) {
    const output = partialContext.$(id);
    assert.match(output.textContent, /未通过校验.*核心定位已单独通过校验/);
    assert.match(output.textContent, /手动重试分析.*刷新页面不会自动重试/);
    assert.doesNotMatch(output.textContent, /尚未找到|无可确认发布时间|深度报告已生成/);
    assert.equal(output.children.find((child) => child.tag === "a").href, "#model-settings");
  }
  const partialRun = { ...partialContext, research: { ready: true, automation: { status: "complete" }, job: { status: "complete", report: { partial: true } } }, settings: { configured: true }, modelBusy: false, submitting: false, dirty: false,
    message: (id, text) => { partialContext.$(id).textContent = text; }, modelLabel: (id) => id,
  };
  require("node:vm").runInNewContext(researchSource.slice(researchSource.indexOf("function renderAutomation("), researchSource.indexOf("function titleOverviewContent(")), partialRun);
  partialRun.renderAutomation(); partialRun.updateRunButton();
  assert.match(partialContext.$("automation-status").textContent, /核心定位已生成.*待手动重试/);
  assert.equal(partialContext.$("research-run").textContent, "手动重试分析");
  assert.equal(partialContext.$("research-run").disabled, false);
  console.log("Research logic passed: explicit model selection, model-operation recovery, report versions, five-part layout, dated positioning, partial validation results and stale account responses.");
})().catch((error) => { console.error(error); process.exitCode = 1; });
