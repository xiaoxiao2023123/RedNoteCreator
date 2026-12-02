// Synthetic browser smoke. No backend, real account, or external data needed.
// Optional: RNC_PLAYWRIGHT_MODULE=/path/to/playwright
// Optional: RNC_CHROME_EXECUTABLE=/path/to/chrome
const { chromium } = require(process.env.RNC_PLAYWRIGHT_MODULE || "playwright");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const root = path.resolve(__dirname, "..");
const output = path.join(root, "artifacts/ui");
fs.mkdirSync(output, { recursive: true });

const post = {
  note_id: "abcdef0123456789abcdef01",
  title: "测试作品：把 AI 工具用在真实任务里",
  url: "https://www.xiaohongshu.com/explore/abcdef0123456789abcdef01",
  published_at: "2026-11-25T08:00:00Z",
  body: "案例与步骤",
};
const state = {
  owner: {
    creator_id: "abcdef0123456789abcdef02",
    display_name: "测试博主",
    profile_url: "https://www.xiaohongshu.com/user/profile/abcdef0123456789abcdef02",
  },
  coverage: { own_posts: 12, peers: 2, peer_posts: 8, interactions: 3, unknown_publication_time: 2 },
  report: {
    profile: {
      post_count: 12,
      summary: "测试数据：围绕工具实践与职场经验分享。",
      topics: [{ label: "AI 工具", count: 8, evidence: [post] }],
      styles: [{ label: "实践教程", count: 6, evidence: [post] }],
      formats: [{ label: "video", count: 12, evidence: [post] }],
    },
    peers: [{
      creator_id: "abcdef0123456789abcdef03",
      display_name: "同行测试账号",
      profile_url: "https://www.xiaohongshu.com/user/profile/abcdef0123456789abcdef03",
      similarity: 0.6,
      post_count: 4,
      shared_topics: ["AI 工具"],
      shared_styles: ["实践教程"],
      differences: ["对方更常使用分步骤教学。"],
      learning_points: ["学习开头如何描述具体场景。"],
      evidence: [post],
    }],
    latest_post: post,
    audience: {
      expected: [{ label: "希望提高工作效率的工具使用者", basis: "根据主题推测", evidence: [post] }],
      observed: {
        interaction_count: 3,
        unique_actors: 2,
        repeat_actors: 1,
        actors: [{ actor_id: "fixture-actor", display_name: "<img src=x onerror=alert(1)>", self_description: "公开自述测试", interaction_count: 2, interacted_post_count: 2 }],
        needs: [{ label: "需要操作步骤", count: 2, evidence: [post] }],
        hours: [{ hour: 20, count: 2 }],
        unknown_time_count: 1,
      },
      limitations: ["互动样本不代表所有观看者。"],
    },
    guidance: [{ title: "补充实操案例", reason: "给出可复现的步骤。", evidence: [post] }],
    limitations: ["这是测试数据，仅用于 UI 验收。"],
  },
  tasks: [{ status: "pending", type: "search", id: "fixture-task" }],
};

async function main() {
  const browser = await chromium.launch({
    executablePath: process.env.RNC_CHROME_EXECUTABLE || undefined,
    headless: true,
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.addInitScript(() => {
      window.testTimeouts = [];
      const schedule = window.setTimeout;
      window.setTimeout = (callback, delay, ...args) => {
        window.testTimeouts.push(delay);
        return schedule(callback, delay, ...args);
      };
    });
    const errors = [];
    const writes = [];
    const external = [];
    let stateError = false;
    let fixture = { owner: null, coverage: {}, tasks: [], report: {} };
    const modelsCatalog = [{ id: "deepseek-flash", name: "DeepSeek-V4.1-Flash" }, { id: "deepseek-v4-pro", name: "DeepSeek-V4-Pro" }];
    let modelSettings = { provider: "deepseek", base_url: "https://api.deepseek.com", model: "deepseek-flash", configured: false, has_api_key: false, providers: [], models_catalog: modelsCatalog, auto_analyze: true };
    let researchFixture = {
      strategy: "representative", ready: false, message: "选中的作品正文尚不完整", job: null, automation: { status: "off", message: "保存配置后开始首轮" },
      coverage: { own_posts: 12, own_bodies: 1, peer_posts: 8, peer_bodies: 0, peer_creators: 2 },
      sample: [{ ...post, source_id: "own:1", role: "own", creator_name: "测试博主", has_body: true, detail_read: true }, { ...post, source_id: "peer:1", role: "peer", creator_name: "测试同行", has_body: false, detail_read: false }],
    };
    const reference = { source_id: "own:1", quote: "<img src=x onerror=alert(1)> 测试引用", url: "https://malicious.example/ignored" };
    const reportFixture = {
      positioning: { summary: "深度测试：具体任务里的工具实测", evidence: [reference] },
      own_content: [{ source_id: "own:1", main_point: "工具解决具体任务", structure: "问题—步骤—验证", strength: "案例明确", weakness: "未写失败条件" }],
      peers: [{ creator_id: "peer", summary: "同行使用分步演示", similarities: ["都谈工具"], differences: ["对方列出输入条件"], learn: [{ action: "在演示前列出输入条件", reason: "帮助读者复现", evidence: [reference] }], sources: "未披露原始资料，不能确认" }],
      latest: { source_id: "own:1", diagnosis: "缺少复现条件", changes: [{ action: "补充版本与输入", reason: "让结果可复核", evidence: [reference] }], title_options: ["实测：让工具处理重复任务"], opening: "先从一个重复任务开始。", outline: ["输入", "步骤", "结果"], closing: "试着用自己的任务验证。", audience: [{ segment: "希望复现工作流的人", reason: "正文提供任务步骤", validation: "观察评论是否询问输入条件" }], experiment: "下一篇补充版本信息，对照具体提问变化" },
      limitations: ["仅合成样本，不能代表整个账号"], sources: [{ ...post, source_id: "own:1", creator_name: "测试博主", role: "own" }], model: "deepseek-flash", provider: "deepseek", generated_at: "2026-12-02T04:00:00Z", usage: { total_tokens: 1200 },
    };
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/*", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== "http://rnc-test.local") {
        external.push(url.href);
        return route.abort();
      }
      if (url.pathname.startsWith("/api/creator/")) {
        assert.equal(request.headers().authorization, undefined);
        let body = fixture;
        if (request.method() === "POST") {
          assert.equal(request.headers()["x-rednotecreator"], "1");
          writes.push(url.pathname);
        }
        if (url.pathname.endsWith("/state") && stateError) {
          return route.fulfill({ status: 503, json: { detail: "测试服务暂不可用" } });
        }
        if (url.pathname.endsWith("/draft")) body = {
          alignment: "与已采集的工具实践主题一致",
          expected_audience: ["实践者"],
          suggestions: [{ title: "补充一个失败场景", reason: "帮助读者判断适用条件", evidence: [post] }],
          references: [post], limitations: [],
        };
        if (url.pathname.endsWith("/discover")) body = { queued: 2, message: "已安排两个测试任务" };
        if (url.pathname.endsWith("/model-settings")) {
          if (request.method() === "POST") {
            const { api_key, ...configuration } = request.postDataJSON();
            assert.equal(configuration.auto_analyze, true);
            modelSettings = { ...modelSettings, ...configuration, configured: true, has_api_key: Boolean(api_key) || modelSettings.has_api_key, automation: { status: "preparing", message: "后台正在准备首轮样本" } };
            researchFixture.automation = modelSettings.automation;
          }
          body = modelSettings;
        }
        if (url.pathname.endsWith("/model-catalog")) body = { models: modelsCatalog, key_status: "provided", balance: [{ currency: "CNY", total_balance: "1.00" }] };
        if (url.pathname.endsWith("/model-test")) body = { ok: true, message: "模型连接测试成功", models: ["deepseek-flash"], balance: [{ currency: "CNY", total_balance: "1.00" }] };
        if (url.pathname.endsWith("/research-state")) body = researchFixture;
        if (url.pathname.endsWith("/research-select")) { researchFixture.strategy = request.postDataJSON().strategy; body = researchFixture; }
        if (url.pathname.endsWith("/research-prepare")) {
          researchFixture = { ...researchFixture, ready: true, message: "测试样本正文已准备", sample: researchFixture.sample.map((item) => ({ ...item, has_body: true, detail_read: true })) };
          body = { queued: 0, task_ids: [], message: "测试样本正文已准备" };
        }
        if (url.pathname.endsWith("/research-run")) {
          researchFixture.job = { id: "research-fixture", status: "running", model: "deepseek-flash", provider: "deepseek" };
          researchFixture.automation = { status: "running", message: "测试模型正在分析" };
          return route.fulfill({ status: 202, json: researchFixture.job });
        }
        return route.fulfill({ json: body });
      }
      const relative = url.pathname.startsWith("/popup/")
        ? `extension/popup/${path.basename(url.pathname)}`
        : `src/rednote_creator/web/${path.basename(url.pathname) || "index.html"}`;
      const file = path.join(root, relative);
      if (!fs.existsSync(file)) return route.fulfill({ status: 404, body: "Missing fixture asset" });
      const type = path.extname(file);
      return route.fulfill({
        body: fs.readFileSync(file),
        contentType: type === ".css" ? "text/css" : type === ".js" ? "text/javascript" : "text/html",
      });
    });
    await page.goto("http://rnc-test.local/");
    await page.getByText("连接你的小红书账号", { exact: true }).waitFor();
    assert.equal(await page.locator("#discover").isDisabled(), true);
    assert.equal(await page.locator("#data-debug").evaluate((element) => element.open), false);
    await page.locator("#data-debug > summary").click();
    fixture = state;
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("测试博主 · 创作档案").waitFor();
    assert.equal(await page.locator("#discover").isDisabled(), true);
    fixture = { ...state, report: { ...state.report, peers: [] }, tasks: [1, 2, 3].map((id) => ({ id: String(id), type: "search", status: "pending" })) };
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("已有 3 个采集任务排队", { exact: false }).waitFor();
    assert.match(await page.locator("#peer-content").textContent(), /无需重复点击发现/);
    await page.getByText("查看采集任务明细", { exact: true }).click();
    assert.equal(await page.locator("#task-list strong").count(), 3);
    fixture = { ...fixture, tasks: [{ id: "running", type: "creator", status: "in_progress" }] };
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("扩展正在采集作品", { exact: false }).waitFor();
    await page.getByText("作者主页采集 · 采集中", { exact: true }).waitFor();
    fixture = { ...fixture, tasks: [{ id: "failed", type: "search", status: "failed", error: "login_required <img src=x onerror=alert(1)>" }] };
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByRole("button", { name: "重试失败任务" }).waitFor();
    assert.match(await page.locator("#task-list").textContent(), /login_required/);
    assert.equal(await page.locator("#task-list img").count(), 0);
    fixture = { ...fixture, tasks: [{ id: "complete", type: "search", status: "completed" }] };
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("采集任务已完成，但当前作品样本", { exact: false }).waitFor();
    fixture = { ...state, tasks: [{ id: "complete", type: "search", status: "completed" }] };
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("同行测试账号", { exact: true }).waitFor();
    await page.getByText("查看互动账号与公开自述").click();
    assert.equal(await page.locator("#audience-content img").count(), 0);
    await page.locator("#draft-title").fill("如何用 AI 处理重复工作");
    await page.locator("#draft-body").fill("先选择实际案例，再演示具体步骤。");
    await page.getByRole("button", { name: "分析这篇草稿" }).click();
    await page.getByText("补充一个失败场景").waitFor();
    assert.ok(writes.includes("/api/creator/draft"));
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    assert.ok(await page.locator(".intro .eyebrow").evaluate((el) => el.getBoundingClientRect().top > 75));
    await page.screenshot({ path: path.join(output, "desktop-test.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    await page.screenshot({ path: path.join(output, "mobile-test.png") });
    await page.locator("#audience").scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, "mobile-audience-test.png") });
    await page.getByRole("button", { name: "发现同类博主" }).click();
    await page.getByText("已安排两个测试任务").waitFor();
    stateError = true;
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("测试服务暂不可用").waitFor();
    stateError = false;
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("已连接本地服务", { exact: true }).waitFor();
    assert.equal(await page.locator("#draft-body").inputValue(), "先选择实际案例，再演示具体步骤。");
    await page.locator("#setup-details").evaluate((element) => { element.open = true; });
    await page.locator("#goal").fill("尚未保存的新方向");
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.waitForFunction(() => !document.getElementById("refresh").disabled);
    assert.equal(await page.locator("#goal").inputValue(), "尚未保存的新方向");
    fixture = {
      ...state,
      owner: { ...state.owner, creator_id: "abcdef0123456789abcdef04", display_name: "切换账号测试", profile_url: "https://www.xiaohongshu.com/user/profile/abcdef0123456789abcdef04", goal: "另一个账号的方向" },
    };
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("切换账号测试 · 创作档案").waitFor();
    assert.equal(await page.locator("#goal").inputValue(), "另一个账号的方向");
    assert.match(await page.locator("#draft-result").textContent(), /账号已切换/);
    assert.equal(await page.locator("#draft-body").inputValue(), "先选择实际案例，再演示具体步骤。");

    // Saving once enables server automation; reads never dispatch a paid run.
    await page.locator("#data-debug").evaluate((element) => { element.open = false; });
    await page.locator("#sample-controls > summary").click();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    await page.locator("#research-refresh").click();
    await page.getByText("本次选中 2 篇，其中 1 篇有正文。", { exact: false }).waitFor();
    assert.equal(await page.locator("#model-base-field").isVisible(), false);
    assert.equal(await page.locator("#model-key").getAttribute("required") !== null, true);
    assert.equal(await page.locator("#model-name option:checked").textContent(), "DeepSeek-V4.1-Flash");
    await page.locator("#model-save").click();
    assert.equal(writes.filter((url) => url.endsWith("/model-settings")).length, 0);
    await page.locator("#research-strategy").selectOption("recent");
    await page.waitForFunction(() => !document.getElementById("research-strategy").disabled);
    assert.equal(researchFixture.strategy, "recent");
    const selectionCount = writes.filter((url) => url.endsWith("/research-select")).length;
    await page.locator("#research-resample").click();
    await page.waitForFunction(() => !document.getElementById("research-resample").disabled);
    assert.equal(writes.filter((url) => url.endsWith("/research-select")).length, selectionCount + 1);
    assert.equal(writes.filter((url) => url.endsWith("/research-prepare")).length, 0);
    await page.locator("#model-key").fill("fixture-key-not-real");
    await page.locator("#model-name").selectOption("deepseek-v4-pro");
    await page.locator("#model-catalog").click();
    await page.getByText("已读取 2 个可选模型", { exact: false }).waitFor();
    assert.equal(await page.locator("#model-key").inputValue(), "fixture-key-not-real");
    assert.equal(await page.locator("#model-name").inputValue(), "deepseek-v4-pro");
    assert.equal(writes.filter((url) => url.endsWith("/model-settings")).length, 0);
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    await page.locator("#model-name").selectOption("deepseek-flash");
    await page.locator("#model-save").click();
    await page.getByText("正在准备少量样本", { exact: false }).waitFor();
    assert.equal(writes.filter((url) => url.endsWith("/model-settings")).length, 1);
    assert.equal(await page.locator("#model-key").inputValue(), "");
    assert.equal(await page.locator("#model-key").getAttribute("required"), null);
    assert.match(await page.locator("#model-key-hint").textContent(), /本机已保存；留空沿用/);
    assert.equal((await page.locator("body").textContent()).includes("fixture-key-not-real"), false);
    assert.equal(await page.locator("#model-settings").evaluate((element) => element.open), false);
    assert.match(await page.locator("#model-settings-summary").textContent(), /密钥已保存在本机/);
    await page.locator("#model-settings-summary").click();
    await page.locator("#model-test").click();
    await page.getByText("模型连接测试成功", { exact: false }).waitFor();
    assert.equal(writes.filter((url) => url.endsWith("/model-settings")).length, 1);
    assert.equal(await page.evaluate(() => window.testTimeouts.filter((delay) => delay === 90000).length), 3);
    assert.ok(await page.evaluate(() => window.testTimeouts.includes(20000)));
    // Simulate the backend finishing its evidence preparation and starting work.
    researchFixture.automation = { status: "dispatching", message: "后台提交中" };
    await page.locator("#research-refresh").click();
    await page.getByText("正在提交首轮分析", { exact: false }).waitFor();
    assert.equal(await page.locator("#research-run").isDisabled(), true);
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    researchFixture = { ...researchFixture, ready: true, automation: { status: "waiting_model", message: "另一个账号的模型请求仍在运行" } };
    await page.locator("#research-refresh").click();
    await page.getByText("等待其他分析完成，之后会自动继续", { exact: false }).waitFor();
    assert.equal(await page.locator("#research-run").isDisabled(), true);
    assert.equal(await page.locator("#research-run").textContent(), "等待其他分析完成");
    assert.equal(await page.locator("#automation-status.error-text").count(), 0);
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    researchFixture = { ...researchFixture, ready: true, message: "测试样本正文已准备", automation: { status: "running", message: "首轮自动分析中" }, job: { id: "auto-first", status: "running", model: "deepseek-flash", provider: "deepseek" } };
    await page.locator("#research-refresh").click();
    await page.getByText("模型分析进行中", { exact: true }).waitFor();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    researchFixture.job = { ...researchFixture.job, status: "complete", report: reportFixture };
    researchFixture.automation = { status: "complete", message: "首轮报告完成" };
    await page.locator("#research-refresh").click();
    await page.getByText("深度测试：具体任务里的工具实测", { exact: true }).waitFor();
    assert.match(await page.locator("#research-report").textContent(), /受众假设，需用实际浏览和互动反馈验证/);
    assert.match(await page.locator("#research-report").textContent(), /建议稿，不代表已经发生的真实经历/);
    assert.equal(await page.getByRole("heading", { name: "开头建议稿", exact: true }).count(), 1);
    assert.equal(await page.locator("#research-report img").count(), 0);
    assert.equal(await page.locator('#research-report a[href*="malicious"]').count(), 0);
    assert.ok(await page.locator('#research-report a[href^="https://www.xiaohongshu.com/"]').count() > 0);
    await page.locator("#research-report").screenshot({ path: path.join(output, "deep-report-test.png") });
    // Polling a completed or failed job never repeats a paid call.
    await page.locator("#research-refresh").click();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    researchFixture.job = { ...researchFixture.job, id: "failed-report", status: "failed", error: "测试模型余额不足", report: null };
    researchFixture.automation = { status: "failed", message: "测试模型余额不足" };
    await page.locator("#research-refresh").click();
    await page.getByText("分析失败：测试模型余额不足", { exact: true }).waitFor();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    await page.getByRole("button", { name: "手动重试分析" }).click();
    await page.getByText("模型分析进行中", { exact: true }).waitFor();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 1);

    // The popup uses a stub extension runtime, never a real browser account.
    await page.addInitScript(() => {
      window.testMessages = [];
      window.testPopupStatus = { next_poll_at: Date.now() + 60000, last_poll_at: Date.now(), waiting_reason: "server_wait", error: "任务请求失败：fixture_network_error" };
      let backend = "http://127.0.0.1:18421";
      window.chrome = {
        runtime: { sendMessage: async (message) => {
          window.testMessages.push(message);
          if (message.type === "SET_BACKEND") backend = message.backend_url;
          return { ok: true, backend_url: backend, connected: true, pending_results: 0, ...window.testPopupStatus };
        } },
        tabs: { create: async (options) => window.testMessages.push(options) },
      };
    });
    await page.goto("http://rnc-test.local/popup/popup.html");
    await page.getByText("已连接本地服务", { exact: true }).waitFor();
    assert.match(await page.locator("#poll-status").textContent(), /下次检查：.*北京时间/);
    assert.match(await page.locator("#poll-status").textContent(), /后端要求等待/);
    assert.match(await page.locator("#background-error").textContent(), /fixture_network_error/);
    await page.getByRole("button", { name: "打开创作者工作台 ↗" }).click();
    assert.ok(await page.evaluate(() => window.testMessages.some((message) => message.type === "OPEN_WORKSPACE")));
    await page.getByText("本地服务地址", { exact: true }).click();
    await page.locator("#backend-url").fill("https://remote.example");
    await page.getByRole("button", { name: "保存地址" }).click();
    await page.getByText("请输入本机服务地址", { exact: false }).waitFor();
    assert.equal(await page.evaluate(() => window.testMessages.filter((message) => message.type === "SET_BACKEND").length), 0);
    await page.locator("#backend-url").fill("http://127.0.0.1:19421");
    await page.getByRole("button", { name: "保存地址" }).click();
    await page.waitForFunction(() => window.testMessages.some((message) => message.type === "SET_BACKEND"));
    assert.ok(await page.evaluate(() => window.testMessages.some((message) => message.backend_url === "http://127.0.0.1:19421")));
    await page.screenshot({ path: path.join(output, "popup-test.png") });
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    console.log("UI smoke passed: empty/error states, same-origin writes, safe text, draft, discovery, responsive layout, popup settings and launch.");
  } finally {
    await browser.close();
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
