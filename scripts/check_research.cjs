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
  assert.equal(isLegacyReport({ prompt_version: "4", revisions: [] }, { prompt_version: "7" }), true);
  assert.equal(isLegacyReport({ prompt_version: "7", legacy_format: true }), true);
  assert.equal(isLegacyReport({ prompt_version: "7", revisions: [] }), false);
  assert.equal(isLegacyReport({ revisions: [] }, { prompt_version: "7" }), false);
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
  console.log("Research logic passed: explicit model selection, model-operation recovery, report versions and stale account responses.");
})().catch((error) => { console.error(error); process.exitCode = 1; });
