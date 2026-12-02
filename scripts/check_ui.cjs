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
    const errors = [];
    const writes = [];
    const external = [];
    let stateError = false;
    let fixture = { owner: null, coverage: {}, tasks: [], report: {} };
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
