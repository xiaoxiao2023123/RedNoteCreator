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
  assert.equal(isLegacyReport({ prompt_version: "4", revisions: [] }, { prompt_version: "6" }), true);
  assert.equal(isLegacyReport({ prompt_version: "6", legacy_format: true }), true);
  assert.equal(isLegacyReport({ prompt_version: "6", revisions: [] }), false);
  assert.equal(isLegacyReport({ revisions: [] }, { prompt_version: "6" }), false);
  assert.equal(isLegacyReport({ prompt_version: "6" }, {}, "7"), true);
  assert.equal(isLegacyReport({ prompt_version: "7" }, {}, "7"), false);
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
  console.log("Research logic passed: explicit model selection, saved settings, report versions and account-switch state race.");
})().catch((error) => { console.error(error); process.exitCode = 1; });
