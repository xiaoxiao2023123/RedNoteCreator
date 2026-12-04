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
    async function setDetails(selector, open = true) {
      if (await page.locator(selector).evaluate((element) => element.open) !== open) await page.locator(`${selector} > summary`).click();
      assert.equal(await page.locator(selector).evaluate((element) => element.open), open);
    }
    async function discoverByPositioning() {
      const button = page.locator("#creator-positioning-discover");
      assert.equal(await button.isDisabled(), false);
      const before = writes.filter((url) => url.endsWith("/peer-study")).length;
      const paidBefore = writes.filter((url) => url.endsWith("/research-run")).length;
      const response = page.waitForResponse((result) => result.url().endsWith("/api/creator/peer-study") && result.request().method() === "POST");
      await button.click();
      assert.equal((await response).status(), 200);
      await page.locator("#creator-positioning-feedback").filter({ hasText: "模型已完成候选分析" }).waitFor();
      await page.getByText("1. 模型选中的账号", { exact: true }).waitFor();
      await page.waitForFunction(() => !document.getElementById("creator-positioning-discover").disabled);
      assert.equal(writes.filter((url) => url.endsWith("/peer-study")).length, before + 1);
      assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, paidBefore);
    }
    const catalogPayloads = [];
    let holdNextCatalog = false, releaseCatalog, notifyCatalogHeld;
    const external = [];
    let stateError = false;
    let holdNextState = false, releaseState, notifyStateHeld, notifyStateReleased;
    let saveAutomationStatus = "preparing";
    let fixture = { owner: null, coverage: {}, tasks: [], report: {} };
    const modelsCatalog = [{ id: "deepseek-flash", name: "DeepSeek-V4.1-Flash" }, { id: "deepseek-v4-pro", name: "DeepSeek-V4-Pro" }];
    let modelSettings = { provider: "deepseek", base_url: "https://api.deepseek.com", model: "deepseek-flash", settings_saved: false, configured: false, has_api_key: false, providers: [], models_catalog: modelsCatalog, auto_analyze: true };
    const ownSamples = Array.from({ length: 7 }, (_, index) => ({ ...post, title: `自己的定位样本 ${index + 1}`, source_id: `own:${index + 1}`, role: "own", creator_name: "测试博主", has_body: index < 5, detail_read: index < 5, sample_reason: index < 5 ? `真实最近第 ${index + 1} 篇` : "历史标题分组代表", title_group: index < 5 ? "工作日记" : index === 5 ? "工具实践" : "标题线索不足", title_group_id: index < 5 ? "diary" : index === 5 ? "tools" : "insufficient" }));
    const peerSamples = Array.from({ length: 4 }, (_, index) => ({ ...post, title: `同行对照样本 ${index + 1}`, source_id: `peer:${index + 1}`, role: "peer", creator_name: `测试同行 ${Math.floor(index / 2) + 1}`, has_body: false, detail_read: false, sample_reason: "近期同行对照", title_group: "工具实践", title_group_id: "tools" }));
    const titleOverview = { observed_title_count: 12, total_post_count: 13, group_count: 5, shown_group_count: 3, omitted_group_count: 2, omitted_title_count: 2, truncated: true, groups: [
      { id: "diary", label: "工作日记", count: 6, selected_count: 5, representative_titles: ["一天的工作记录"] },
      { id: "tools", label: "工具实践", count: 3, selected_count: 1, representative_titles: ["<img src=x onerror=alert(1)> 合成标题"] },
      { id: "insufficient", label: "标题线索不足", count: 1, selected_count: 1, representative_titles: ["随记"] },
    ], limitations: ["标题规则不等于语义理解，不能代表全部历史。"] };
    delete peerSamples[0].sample_reason; delete peerSamples[0].title_group;
    let recentOwnLimit = 5;
    const missingCore = { status: "missing", positioning: null, sources: [], publication: {}, discovery: { status: "waiting_positioning", queries: [], message: "先生成核心定位，再寻找同行" } };
    let researchFixture = {
      prompt_version: "8", strategy: "representative", ready: false, message: "新增定位样本需要补读", job: null, automation: { status: "off", message: "保存配置后开始首轮" },
      core_positioning: missingCore, revision_source_ids: ["own:1", "own:2"], title_overview: titleOverview,
      coverage: { own_posts: 7, own_bodies: 5, own_details: 5, own_required_bodies: 5, peer_posts: 4, peer_bodies: 0, peer_creators: 2 },
      sample: [...ownSamples, ...peerSamples],
    };
    let performanceError = false;
    let holdNextPerformance = false, releasePerformance, notifyPerformanceHeld, notifyPerformanceReleased;
    let holdNextResearch = false, releaseResearch, notifyResearchHeld, notifyResearchReleased;
    const metric = (value, as_of = "2026-11-26T09:00:00Z", cadence = "realtime") => ({ value, as_of, cadence });
    const performancePost = { ...post, content_type: "image", visibility: "public", topic: "实践方法", topic_source: "rule", observed_at: "2026-12-02T08:00:00Z", snapshot_count: 2,
      metrics: { views: metric(300), likes: metric(0), collects: metric(20), avg_watch_seconds: metric(9, null, "daily") },
      milestones: { "1": { status: "partial", metrics: { views: { ...metric(100), age_hours: 25 } } }, "3": { status: "missing", metrics: {} }, "7": { status: "pending", metrics: {} } },
      history: [{ observed_at: "2026-11-26T09:00:00Z", metrics: { views: metric(100) } }, { observed_at: "2026-12-02T08:00:00Z", metrics: { views: metric(300) } }], advice: [] };
    let performanceFixture = { owner_id: state.owner.creator_id,
      sync: { owner_id: state.owner.creator_id, display_name: "测试博主", dashboard_display_name: "测试博主", dashboard_account_number: "123456789", enabled: true, due: false, status: "ok", last_success_at: "2026-12-02T08:00:00Z" },
      posts: [performancePost], topics: [{ topic: "实践方法", content_type: "image", post_count: 1, metrics: { views: { median: 300, count: 1 }, collects: { median: 20, count: 1 }, avg_watch_seconds: { median: 9, count: 1 } }, milestones: { "1": { post_count: 1, metrics: { views: { median: 100, count: 1 } } }, "3": { post_count: 0, metrics: {} }, "7": { post_count: 0, metrics: {} } } }],
      account: { observed_post_count: 1, snapshot_days: 2, latest_observed_at: "2026-12-02T08:00:00Z", post_totals: { views: { value: 300, count: 1, as_of: null } }, official_metrics: null, overall_avg_watch_seconds: null },
      advice: [{ kind: "revise", title: "给案例补适用条件", reason: "有收藏，尚不能证明读完", action: "补充输入和限制", validation: "比较第 7 天收藏与具体提问", evidence: [{ ...post, metrics: { collects: 20 } }] }], limitations: ["单篇时长中位数不是账号观众人均"], milestone_basis: "按真实统计截止时间匹配" };
    const secondPerformancePost = { ...performancePost, published_at: "2026-11-24T08:00:00Z", note_id: "abcdef0123456789abcdef09", title: "生活主题视频样本", topic: "生活记录", content_type: "video", metrics: { impressions: metric(500), views: metric(40), collects: metric(0), follows: metric(0) }, milestones: { "1": { status: "missing", metrics: {} }, "3": { status: "missing", metrics: {} }, "7": { status: "pending", metrics: {} } } };
    performancePost.metrics.impressions = metric(1000);
    performancePost.metrics.follows = metric(2, null);
    performanceFixture.posts.push(secondPerformancePost);
    performanceFixture.publication_counts = { total: 3, topics: [{ topic: "实践方法", count: 2 }, { topic: "生活记录", count: 1 }] };
    const total = (value, count = 1, share_of_account = 1) => ({ value, count, missing_count: 0, as_of: "2026-11-26T09:00:00Z", share_of_account });
    const baseline = { status: "baseline", from_day: "2026-11-26", to_day: "2026-11-26", metrics: {} };
    const change = { status: "available", from_day: "2026-11-26", to_day: "2026-12-02", metrics: { views: { before: 100, after: 300, delta: 200, count: 1, excluded_count: 1, excluded_reasons: { missing_at_start: 1 }, from_as_of_start: "2026-11-26T09:00:00Z", from_as_of_end: "2026-11-26T09:00:00Z", to_as_of_start: "2026-12-02T08:00:00Z", to_as_of_end: "2026-12-02T08:00:00Z" } } };
    performanceFixture.comparison = {
      basis: "只比较固定交集，不把新增覆盖算成增长。",
      account: { post_count: 2, observation_days: 2, last_observed_at: "2026-12-02T08:00:00Z", totals: { impressions: total(1500, 2), views: total(340, 2), collects: total(20, 2), follows: total(2, 2) }, change },
      topics: [
        { topic: "实践方法", post_count: 1, content_types: ["image"], totals: { impressions: total(1000, 1, 2 / 3), views: total(300, 1, 300 / 340), collects: total(20), follows: total(2) }, change },
        { topic: "生活记录", post_count: 1, content_types: ["video"], totals: { impressions: total(500, 1, 1 / 3), views: total(40, 1, 40 / 340), collects: total(0, 1, 0), follows: total(0, 1, 0) }, change: baseline },
      ], posts: performanceFixture.posts,
    };
    const publicMetrics = { likes: { known_posts: 2, total: 10, median: 5 }, collects: { known_posts: 0, total: null, median: null }, comments: { known_posts: 2, total: 0, median: 0 } };
    performanceFixture.peer_comparison = { status: "ready", recent_count: 5, scope_note: "各账号各取最近 5 篇", confirmed: [{ creator_id: "synthetic-peer", display_name: "公开同定位测试", relation: "same_position", reason: "同为个人实践日记", strata: [{ content_type: "image", own: { posts: 2, metrics: publicMetrics }, peer: { posts: 2, metrics: publicMetrics }, own_change: { status: "unknown" }, peer_change: { status: "unknown" } }] }], writing_references: [{ display_name: "写法参考测试", relation: "writing_reference", reason: "身份不同" }], excluded: [{ display_name: "机构候选测试", reason: "定位不同" }], pending: [], limitations: ["公开样本不含同行私密后台；不同观察跨度不能排名"] };
    performanceFixture.peer_comparison.owner_id = state.owner.creator_id;
    performanceFixture.peer_comparison.confirmed[0].explanation = {
      content_comparison: '一个先给工作场景，一个先列实验步骤', hypothesis: '具体场景可能更容易产生共鸣',
      writing_takeaway: '先写一次实际故障，再给复现步骤',
      sources: [{ ...post, side: 'peer', quote: '先把装置放进项目工作流里' }],
      like_sources: [{ ...post, likes: 6 }],
    };
    performanceFixture.peer_comparison.confirmed[0].samples = {
      own: [{ ...post, body_status: 'read' }],
      peer: [{ ...post, title: '同行更早发布的稿件', published_at: '2026-08-02T00:00:00Z', body_status: 'read', likes: 5 }],
    };
    performanceFixture.peer_comparison.confirmed[0].account = {
      own: { posts: 2, previous_posts: 1, metrics: publicMetrics },
      peer: { posts: 2, previous_posts: 3, metrics: publicMetrics },
    };
    performanceFixture.peer_comparison.confirmed[0].strata[0].peer_change = {
      status: "available", from_observed_at: "2026-11-25T08:00:00Z", to_observed_at: "2026-11-28T08:00:00Z", mixed_intervals: true,
      metrics: { likes: { posts: 2, total_delta: 5, median_delta: 2.5 } },
      intervals: [{ note_id: "sample-a", title: "同行合成稿件A", from_observed_at: "2026-11-25T08:00:00Z", to_observed_at: "2026-11-27T08:00:00Z" }, { note_id: "sample-b", title: "同行合成稿件B", from_observed_at: "2026-11-26T08:00:00Z", to_observed_at: "2026-11-28T08:00:00Z" }],
    };
    const unavailableConversion = { status: "excluded", per_1000: null, impressions: 1000, attributed_follows: 2, as_of: null, observed_at: "2026-12-02T08:00:00Z", age_hours: null, reason_codes: ["unknown_cutoff"], reason: "归因关注的统计截止时间未知", exposure_band: "1000_4999" };
    performancePost.conversion = { current: unavailableConversion, d1: { ...unavailableConversion, status: "available", per_1000: 2, as_of: "2026-11-26T09:00:00Z", age_hours: 25, reason_codes: [], reason: "" }, d3: unavailableConversion, d7: { ...unavailableConversion, status: "pending" } };
    const conversionTopic = { topic: "实践方法", content_type: "image", window: "current", post_count: 1, valid_count: 0, excluded_count: 1, excluded_reasons: [{ code: "unknown_cutoff", label: "统计截止时间未知", count: 1 }], impressions: 0, attributed_follows: 0, weighted_per_1000: null, median_per_1000: null, max_post_exposure_share: null, note_ids: [] };
    performanceFixture.conversion = { metric_label: "千曝光归因关注", formula: "follows/impressions*1000", minimum_posts: 3,
      windows: [{ key: "current", label: "当前" }, { key: "d1", label: "第1天" }, { key: "d3", label: "第3天" }, { key: "d7", label: "第7天" }], bands: [{ key: "1000_4999", label: "1000—4999 次曝光" }],
      topics: [conversionTopic], strata: [{ content_type: "image", window: "current", exposure_band: "1000_4999", exposure_label: "1000—4999 次曝光", topics: [conversionTopic], status: "descriptive_only", conclusion: "累计稿龄不同，仅描述，不作主题优劣判断", candidate_topics: [] }], limitations: ["同曝光归一化不代表主题导致关注"] };
    const reference = { source_id: "own:1", quote: "<img src=x onerror=alert(1)> 测试引用", url: "https://malicious.example/ignored" };
    const peerReference = { source_id: "peer:1", quote: "先展示版本和输入条件" };
    const revision = { source_id: "own:1", diagnosis: "缺少复现条件", changes: [
      { action: "补充版本与输入", reason: "让结果可复核", evidence: [reference], peer_example: { creator_id: "peer", ...peerReference, practice: "在演示前列明版本与输入", advantage: "读者能判断自己能否复现" }, benefit: "减少缺少条件造成的误解", validation: "观察评论是否仍反复询问环境" },
      { action: "保留一次失败过程", reason: "单一成功结果不足以判断边界", evidence: [reference], peer_example: null, benefit: "交代适用范围", validation: "检查读者是否能说出限制" },
      { action: "结尾只提一个具体问题", reason: "缩小反馈范围", evidence: [reference], peer_example: null, benefit: "得到可用于下篇的需求", validation: "记录有具体任务的评论" },
    ], title_options: ["实测：让工具处理重复任务", "一次重复任务的工具试验"], opening: "先从一个重复任务开始。", outline: ["输入", "步骤", "结果"], closing: "试着用自己的任务验证。", audience: [{ segment: "希望复现工作流的人", reason: "正文提供任务步骤", validation: "观察评论是否询问输入条件" }], experiment: "下一篇补充版本信息，对照具体提问变化" };
    const reportFixture = {
      prompt_version: "8", legacy_format: false, title_overview: structuredClone(titleOverview),
      positioning: { summary: "深度测试：具体任务里的工具实测", identity: "以亲历任务为线索的个人创作者", readers: "寻找真实工作过程的实践者", distinctive_value: "保留尝试与失败条件", mainline: "用工作日记串起工具实践", expression_style: "第一人称日记，交代尝试与结果", evidence: [reference] },
      own_content: [{ source_id: "own:1", main_point: "工具解决具体任务", structure: "问题—步骤—验证", strength: "案例明确", weakness: "未写失败条件" }],
      peers: [{ creator_id: "peer", relation: "writing_reference", selection_reason: "分步表达适合参考，但机构教程与个人日记的身份和读者诉求不同", selection_evidence: [reference, peerReference], summary: "同行使用分步演示", similarities: ["都谈工具"], differences: ["对方列出输入条件"], learn: [{ action: "在演示前列出输入条件", reason: "帮助读者复现", evidence: [peerReference] }], sources: "未披露原始资料，不能确认" }],
      revisions: [revision, { ...revision, source_id: "own:2", diagnosis: "第二篇只改开头", changes: [{ ...revision.changes[0], action: "开头补一个工作场景", peer_example: null }] }],
      limitations: ["仅合成样本，不能代表整个账号"], sources: [{ ...post, source_id: "own:1", creator_name: "测试博主", role: "own" }, { ...post, title: "上一份工作日记", source_id: "own:2", creator_name: "测试博主", role: "own" }, { ...post, title: "同行的输入条件演示", source_id: "peer:1", creator_name: "测试同行", role: "peer" }], model: "deepseek-flash", provider: "deepseek", generated_at: "2026-12-02T04:00:00Z", usage: { total_tokens: 1200 },
    };
    reportFixture.sources.push(...ownSamples.slice(2).map((sample) => ({ ...sample, role: "own" })), ...peerSamples.slice(2).map((sample) => ({ ...sample, role: "peer" })));
    reportFixture.peers.unshift({ ...reportFixture.peers[0], creator_id: "company", relation: "not_comparable", selection_reason: "机构技术稿与个人日记的身份和表达不同", selection_evidence: [reference, { source_id: "peer:2", quote: "机构技术方法" }] });
    reportFixture.sources.push({ ...post, source_id: "peer:2", creator_name: "机构候选", role: "peer" });
    const readyCore = {
      status: "ready", positioning: reportFixture.positioning, generated_at: reportFixture.generated_at, model: reportFixture.model,
      publication: { scope: "本次定位的七篇证据稿件", post_count: 7, known_date_count: 6, unknown_date_count: 1, earliest_published_at: "2026-10-01T08:00:00Z", latest_published_at: post.published_at },
      sources: reportFixture.sources.filter((source) => source.role === "own").map((source, index) => ({ source_id: source.source_id, note_id: source.note_id, title: source.title, published_at: index === 6 ? null : index === 5 ? "2026-10-01T08:00:00Z" : source.published_at, body_hash: "fixture" })),
      discovery: { status: "ready", queries: [{ keyword: "工程师 工作日记", reason: "寻找以亲历工作过程为主线的个人创作者" }, { keyword: "<img src=x> 工具实测", reason: "测试检索词应按纯文本显示" }], message: "按核心定位的身份、表达和读者需求查找" },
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
        if (url.pathname.endsWith("/state") && holdNextState) {
          holdNextState = false;
          const oldBody = JSON.stringify(fixture);
          notifyStateHeld();
          await new Promise((resolve) => { releaseState = resolve; });
          const response = await route.fulfill({ contentType: "application/json", body: oldBody });
          notifyStateReleased();
          return response;
        }
        if (url.pathname.endsWith("/setup")) {
          fixture = { ...fixture, owner: { ...fixture.owner, ...request.postDataJSON() } };
          body = fixture;
        }
        if (url.pathname.endsWith("/performance")) {
          if (performanceError) return route.fulfill({ status: 503, json: { detail: "测试快照服务暂不可用" } });
          body = fixture.owner?.creator_id === state.owner.creator_id ? performanceFixture : { owner_id: fixture.owner?.creator_id || null, sync: { owner_id: fixture.owner?.creator_id, enabled: true, status: "needs_binding" }, posts: [], topics: [], account: {}, advice: [], limitations: [] };
          if (body === performanceFixture) {
            const start = url.searchParams.get('period_start') || '2026-11-24';
            const end = url.searchParams.get('period_end') || '2026-11-25';
            const chosen = performanceFixture.posts.filter((p) => p.published_at.slice(0, 10) >= start && p.published_at.slice(0, 10) <= end);
            const explicit = url.searchParams.has('period_start');
            const exact = !explicit || (start === '2026-11-24' && end === '2026-11-30');
            const chosenTotals = Object.fromEntries(['impressions', 'views', 'collects', 'follows'].map((key) => {
              const known = chosen.filter((p) => p.metrics[key]); return [key, total(known.reduce((sum, p) => sum + p.metrics[key].value, 0), known.length)];
            }));
            body = { ...performanceFixture, period_analysis: {
              mode: explicit ? 'selected' : 'history', period: { start, end }, previous_period: { start: '2026-11-17', end: '2026-11-23' },
              account_period: explicit ? { start, end } : { start: '2026-11-24', end: '2026-11-30' },
              account_previous_period: { start: '2026-11-17', end: '2026-11-23' }, latest_account_period: { start: '2026-11-24', end: '2026-11-30' },
              history_period: { start: '2026-11-24', end: '2026-11-25' }, available_periods: [{ start: '2026-11-24', end: '2026-11-30' }],
              account: { current: exact ? { observed_at: '2026-12-02T00:00:00Z' } : null, previous: { observed_at: '2026-11-24T00:00:00Z' }, metrics: { views: { current: metric(150), previous: metric(100), delta: 50, relative_change: 0.5 } } },
              publications: { post_count: chosen.length, previous_post_count: 1, unknown_publication_count: 0, note_ids: chosen.map((p) => p.note_id) },
              comparison: { ...performanceFixture.comparison, posts: chosen, account: { ...performanceFixture.comparison.account, post_count: chosen.length, totals: chosenTotals } }, topics: performanceFixture.topics, conversion: performanceFixture.conversion,
            } };
          }
          if (holdNextPerformance) {
            holdNextPerformance = false;
            notifyPerformanceHeld();
            await new Promise((resolve) => { releasePerformance = resolve; });
            const response = await route.fulfill({ json: body });
            notifyPerformanceReleased();
            return response;
          }
        }
        if (url.pathname.endsWith("/performance-settings")) { const payload = request.postDataJSON(); performanceFixture.sync = { ...performanceFixture.sync, ...payload }; body = performanceFixture.sync; }
        if (url.pathname.endsWith("/performance-topic")) { const payload = request.postDataJSON(); performancePost.topic = payload.topic; performancePost.topic_source = "manual"; body = { ok: true }; }
        if (url.pathname.endsWith("/performance-request-sync")) { performanceFixture.sync.status = "requested"; body = performanceFixture.sync; }
        if (url.pathname.endsWith("/draft")) body = {
          alignment: "与已采集的工具实践主题一致",
          expected_audience: ["实践者"],
          suggestions: [{ title: "补充一个失败场景", reason: "帮助读者判断适用条件", evidence: [post] }],
          references: [post], limitations: [],
        };
        if (url.pathname.endsWith("/peer-study")) {
          const payload = request.postDataJSON();
          if (payload.sample_size) {
            performanceFixture.peer_comparison.recent_count = payload.sample_size;
            performanceFixture.peer_comparison.study_message = '已分析每个账号的最近 3 篇';
            return route.fulfill({ json: { message: performanceFixture.peer_comparison.study_message } });
          }
          const candidates = [1, 2, 3, 4].map((rank) => ({
            creator_id: `model-peer-${rank}`, rank, display_name: "模型选中的账号", reason: "个人记录的表达方式 <img src=x>",
            sources: [{ ...post, quote: "这段是模型核对过的正文" }],
          }));
          researchFixture.peer_study = { status: "complete", message: "模型已完成候选分析", candidates };
          body = { message: researchFixture.peer_study.message };
        }
        if (url.pathname.endsWith("/model-settings")) {
          if (request.method() === "POST") {
            const { api_key, ...configuration } = request.postDataJSON();
            assert.equal(configuration.auto_analyze, true);
            modelSettings = { ...modelSettings, ...configuration, settings_saved: true, configured: true, has_api_key: Boolean(api_key) || modelSettings.has_api_key, automation: { status: saveAutomationStatus, message: "后台返回当前首轮状态" } };
            researchFixture.automation = modelSettings.automation;
          }
          body = modelSettings;
        }
        if (url.pathname.endsWith("/model-catalog")) {
          catalogPayloads.push(request.postDataJSON());
          if (holdNextCatalog) {
            holdNextCatalog = false; notifyCatalogHeld();
            await new Promise((resolve) => { releaseCatalog = resolve; });
          }
          body = { models: modelsCatalog, key_status: "provided", balance: [{ currency: "CNY", total_balance: "1.00" }] };
        }
        if (url.pathname.endsWith("/model-test")) body = { ok: true, message: "模型连接测试成功", models: ["deepseek-flash"], balance: [{ currency: "CNY", total_balance: "1.00" }] };
        if (url.pathname.endsWith("/research-state")) {
          body = researchFixture;
          if (holdNextResearch) {
            holdNextResearch = false;
            const oldBody = JSON.stringify(body);
            notifyResearchHeld();
            await new Promise((resolve) => { releaseResearch = resolve; });
            const response = await route.fulfill({ contentType: "application/json", body: oldBody });
            notifyResearchReleased();
            return response;
          }
        }
        if (url.pathname.endsWith("/research-select")) {
          const strategy = request.postDataJSON().strategy;
          const selectedOwn = strategy === "recent" ? ownSamples.slice(0, recentOwnLimit) : ownSamples;
          researchFixture = { ...researchFixture, strategy, sample: [...selectedOwn, ...peerSamples], coverage: { ...researchFixture.coverage, own_posts: selectedOwn.length, own_bodies: Math.min(5, selectedOwn.length), own_details: Math.min(5, selectedOwn.length), own_required_bodies: Math.min(5, selectedOwn.length) }, message: strategy === "recent" && recentOwnLimit < 5 ? "只有 4 篇有可靠日期，未使用未知日期填充最近发稿" : "新增定位样本需要补读", title_overview: { ...titleOverview, groups: titleOverview.groups.map((group) => ({ ...group, selected_count: strategy === "recent" ? group.id === "diary" ? selectedOwn.length : 0 : group.selected_count })) } };
          body = researchFixture;
        }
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
    assert.equal(await page.locator("#creator-positioning-discover").isDisabled(), true);
    assert.equal(await page.locator("#studio-tools").isVisible(), false);
    assert.equal(await page.locator("#creator-positioning").isVisible(), true);
    assert.equal(await page.locator("#sample-controls").evaluate((element) => element.open), false);
    assert.deepEqual(await page.locator("main > section.panel").evaluateAll((elements) => elements.map((element) => element.id)), ["account", "model-settings", "similar-creators", "recent-revisions", "performance"]);
    await page.getByRole("button", { name: "工具", exact: true }).click();
    assert.equal(await page.locator("#task-details, #task-list, #creator-positioning-queries").count(), 0);
    fixture = state;
    await page.getByRole("button", { name: "刷新数据" }).click();
    await page.getByText("测试博主 · 创作档案").waitFor();
    assert.equal(await page.locator("#creator-positioning-discover").isDisabled(), true);
    // Existing history opens at account overview; collection is optional and folded.
    await page.locator("#performance-summary").filter({ hasText: "2 篇已保存" }).waitFor();
    assert.equal(await page.locator("#performance-tab-account").getAttribute("aria-selected"), "true");
    assert.equal(await page.locator("#performance-data-settings").evaluate((element) => element.open), false);
    assert.match(await page.locator("#performance-account-content").textContent(), /账号整体.*本期平台汇总.*150.*100.*\+50.*全部历史作品.*1,500.*340/);
    assert.equal(await page.locator('#performance-account-content > details').first().evaluate((e) => e.open), false);
    assert.equal(await page.locator('#performance-period-start').inputValue(), '2026-11-24');
    assert.equal(await page.locator('#performance-period-end').inputValue(), '2026-11-25');
    assert.match(await page.locator("#performance-account-content").textContent(), /缺少前次记录：1 篇/);
    assert.equal(writes.filter((url) => url.endsWith("/performance-request-sync")).length, 0);
    await page.locator("#performance-tab-posts").click();
    assert.equal(await page.locator("#performance-post-detail").evaluate((element) => element.open), false);
    assert.equal(await page.locator("#performance-comparison-content tbody tr").count(), 2);
    assert.equal(await page.locator('#performance-period-form').isVisible(), false);
    await page.locator('#performance-period-options > summary').click();
    await page.locator('#performance-period-start').fill('2026-11-25');
    await page.locator('#performance-period-end').fill('2026-11-25');
    const appliedPeriod = page.waitForResponse((r) => r.url().includes('period_start=2026-11-25'));
    await page.getByRole('button', { name: '应用时段', exact: true }).click(); await appliedPeriod;
    await page.waitForFunction(() => document.querySelectorAll('#performance-comparison-content tbody tr').length === 1);
    assert.match(await page.locator('#performance-account-content').textContent(), /当前时段缺少账号汇总/);
    const allHistory = page.waitForResponse((r) => r.url().endsWith('/api/creator/performance'));
    await page.locator('#performance-all-history').click(); await allHistory;
    await page.waitForFunction(() => document.querySelectorAll('#performance-comparison-content tbody tr').length === 2);
    const latestPeriod = page.waitForResponse((r) => r.url().includes('period_end=2026-11-30'));
    await page.getByRole('button', { name: '最新后台周期', exact: true }).click(); await latestPeriod;
    await page.locator("#performance-comparison-format").selectOption("video");
    assert.equal(await page.locator("#performance-comparison-content tbody tr").count(), 1);
    assert.match(await page.locator("#performance-comparison-content").textContent(), /生活主题视频样本/);
    await page.locator("#performance-comparison-format").selectOption("");
    await page.locator("#performance-comparison-topic").selectOption("实践方法");
    assert.equal(await page.locator("#performance-comparison-content tbody tr").count(), 1);
    await page.locator("#performance-comparison-window").selectOption("3");
    assert.match(await page.locator("#performance-comparison-content").textContent(), /该时点未采集/);
    await page.locator("#performance-comparison-window").selectOption("7");
    assert.match(await page.locator("#performance-comparison-content").textContent(), /尚未到观察窗口/);
    await page.locator("#performance-comparison-window").selectOption("latest");
    await page.locator("#performance-comparison-content button").first().click();
    assert.match(await page.locator("#performance-post-content").textContent(), /第 1 天.*第 3 天.*第 7 天/);
    assert.match(await page.locator("#performance-post-content").textContent(), /该时点未采集/);
    assert.match(await page.locator("#performance-post-content").textContent(), /尚未到观察窗口/);
    assert.match(await page.locator("#performance-post-content").textContent(), /截止时间未知/);
    assert.match(await page.locator("#performance-post-content .performance-conversion-row").textContent(), /千曝光归因关注.*待核实/);
    assert.match(await page.locator("#performance-post-content .performance-conversion-row").textContent(), /稿龄 25.0 小时/);
    assert.equal(await page.locator("#performance-post-select option").count(), 2);
    await page.locator("#performance-post-content input[aria-label='稿件主题']").fill("个人实战");
    await page.getByRole("button", { name: "保存主题", exact: true }).click();
    await page.getByText("主题已保存，主题分组和建议已更新。", { exact: true }).waitFor();
    assert.equal(performancePost.topic, "个人实战");
    await page.locator("#performance-tab-topics").click();
    assert.match(await page.locator("#performance-topic-content").textContent(), /曝光合计.*贡献.*辅助证据.*作品计数观察/);
    assert.match(await page.locator("#performance-conversion").textContent(), /哪些主题更容易带来关注/);
    assert.match(await page.locator("#performance-conversion").textContent(), /待核实/);
    assert.match(await page.locator("#performance-conversion").textContent(), /统计截止时间未知/);
    assert.equal((await page.locator("#performance-conversion").textContent()).includes("优先验证方向"), false);
    await page.locator('#performance-topic-content > details').filter({ hasText: '辅助分析：同稿龄' }).locator('summary').first().click();
    await page.locator("#performance-exposure-band").selectOption("1000_4999");
    assert.match(await page.locator("#performance-conversion").textContent(), /累计稿龄不同，仅描述/);
    await page.locator("#performance-topic-window").selectOption("3");
    assert.match(await page.locator("#performance-topic-content").textContent(), /无该时点记录/);
    await page.locator("#performance-tab-account").click();
    assert.match(await page.locator("#performance-account-content").textContent(), /不等于账号净增/);
    await page.locator("#performance-tab-peers").click();
    assert.equal(await page.locator('#performance-period-form').isVisible(), false);
    assert.match(await page.locator("#performance-peer-content").textContent(), /公开同定位测试.*公开点赞累计.*未采集/);
    assert.match(await page.locator("#performance-peer-content").textContent(), /一个先给工作场景.*先把装置放进项目工作流里.*具体场景可能更容易产生共鸣.*同行更早发布的稿件.*5 赞/);
    assert.match(await page.locator("#performance-peer-content").textContent(), /下一篇可以试.*先写一次实际故障.*同行点赞差异的可能因素.*6 赞/);
    assert.equal(await page.getByRole("heading", { name: "写法参考测试", exact: true }).count(), 0);
    assert.doesNotMatch(await page.locator("#performance-peer-content").textContent(), /同发布区间|近30天|所选时段发布样本/);
    assert.match(await page.locator("#performance-peer-content").textContent(), /各稿观察起止不同.*统一期间.*逐稿观察区间.*同行合成稿件A.*同行合成稿件B/);
    await page.locator('#performance-peer-size').selectOption('3');
    const peerRun = page.waitForRequest((request) => request.url().endsWith('/peer-study') && request.method() === 'POST');
    await page.locator('#performance-peer-run').click();
    assert.deepEqual((await peerRun).postDataJSON(), { sample_size: 3 });
    await page.getByText('已分析每个账号的最近 3 篇', { exact: true }).waitFor();
    const typography = await page.locator('#research-disclosure').evaluate((node) => ({
      disclosure: parseFloat(getComputedStyle(node).fontSize),
      button: parseFloat(getComputedStyle(document.querySelector('#research-run')).fontSize),
      status: parseFloat(getComputedStyle(document.querySelector('#research-status')).fontSize),
    }));
    assert.ok(typography.disclosure < typography.button && typography.status < typography.button);
    await page.locator("#performance-data-settings > summary").click();
    await page.locator("#performance-sync").click();
    await page.getByText("已请求同步。保持 Chrome", { exact: false }).waitFor();
    assert.ok(writes.includes("/api/creator/performance-request-sync"));
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    performanceError = true;
    await page.locator("#performance-refresh").click();
    await page.getByText("测试快照服务暂不可用", { exact: true }).waitFor();
    assert.match(await page.locator("#performance-account-content").textContent(), /1,500.*340/);
    assert.equal(await page.locator("#performance-comparison-content tbody tr").count(), 2);
    performanceError = false;
    await page.locator("#performance-refresh").click();
    await page.waitForFunction(() => !document.getElementById("performance-feedback").textContent);
    await page.locator("#performance-tab-posts").click();
    await setDetails("#sample-controls");
    researchFixture.core_positioning = { ...readyCore, discovery: { ...readyCore.discovery, status: "waiting_positioning" } };
    await page.locator("#research-refresh").click();
    await page.locator("#creator-positioning-status").filter({ hasText: "当前定位" }).waitFor();
    assert.equal(await page.locator("#creator-positioning-discover").isDisabled(), true);
    researchFixture.core_positioning = readyCore;
    await page.locator("#research-refresh").click();
    await page.waitForFunction(() => !document.getElementById("creator-positioning-discover").disabled);
    await setDetails("#sample-controls", false);
    await discoverByPositioning();
    assert.equal(await page.locator("#peer-content article").count(), 4);
    assert.equal(await page.locator("#peer-content blockquote").count(), 4);
    assert.match(await page.locator("#peer-content").textContent(), /模型选中的账号.*个人记录的表达方式/);
    assert.equal(await page.locator("#peer-content img").count(), 0);
    assert.doesNotMatch(await page.locator("#similar-creators").textContent(), /规则初筛|采集任务明细|login_required/);
    await setDetails("#audience");
    await page.getByText("查看互动账号与公开自述").click();
    await setDetails("#draft");
    assert.equal(await page.locator("#audience-content img").count(), 0);
    await page.locator("#draft-title").fill("如何用 AI 处理重复工作");
    await page.locator("#draft-body").fill("先选择实际案例，再演示具体步骤。");
    await page.getByRole("button", { name: "分析这篇草稿" }).click();
    await page.getByText("补充一个失败场景").waitFor();
    assert.ok(writes.includes("/api/creator/draft"));
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    assert.equal(await page.locator("#account #coverage").count(), 0);
    assert.match(await page.locator("#publication-counts").innerText(), /已记录发稿 3 篇[\s\S]*实践方法 2 篇 · 生活记录 1 篇/);
    assert.ok(await page.locator(".section-nav").evaluate((el) => el.getBoundingClientRect().top >= document.querySelector(".topbar").getBoundingClientRect().bottom));
    await page.screenshot({ path: path.join(output, "desktop-test.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    await page.screenshot({ path: path.join(output, "mobile-test.png") });
    await page.locator("#audience").scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, "mobile-audience-test.png") });
    await discoverByPositioning();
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
    // Hold both old-owner snapshots and research while the account changes.
    researchFixture.core_positioning = readyCore;
    await page.locator("#sample-controls > summary").click();
    const oldResearchHeld = new Promise((resolve) => { notifyResearchHeld = resolve; });
    const oldResearchReleased = new Promise((resolve) => { notifyResearchReleased = resolve; });
    holdNextResearch = true;
    await page.locator("#research-refresh").click();
    await oldResearchHeld;
    const oldPerformanceHeld = new Promise((resolve) => { notifyPerformanceHeld = resolve; });
    const oldPerformanceReleased = new Promise((resolve) => { notifyPerformanceReleased = resolve; });
    holdNextPerformance = true;
    await page.locator("#performance-refresh").click();
    await oldPerformanceHeld;
    researchFixture = { ...researchFixture, core_positioning: missingCore, peer_study: null, message: "新账号的正文状态" };
    const oldStateHeld = new Promise((resolve) => { notifyStateHeld = resolve; });
    const oldStateReleased = new Promise((resolve) => { notifyStateReleased = resolve; });
    holdNextState = true;
    await page.getByRole("button", { name: "刷新数据" }).click();
    await oldStateHeld;
    await page.locator("#profile-url").fill("https://www.xiaohongshu.com/user/profile/abcdef0123456789abcdef04");
    await page.locator("#display-name").fill("切换账号测试");
    await page.locator("#goal").fill("另一个账号的方向");
    await page.getByRole("button", { name: "保存账号", exact: true }).click();
    await page.getByText("切换账号测试 · 创作档案").waitFor();
    releaseState();
    await oldStateReleased;
    await page.waitForFunction(() => !document.getElementById("refresh").disabled);
    assert.equal(await page.locator("#account-title").textContent(), "切换账号测试 · 创作档案");
    assert.equal(await page.locator("#goal").inputValue(), "另一个账号的方向");
    await page.locator("#performance-summary").filter({ hasText: "0 篇已保存" }).waitFor();
    assert.equal(await page.locator("#performance-post-select option").count(), 1);
    assert.equal((await page.locator("#performance-post-content").textContent()).includes(post.title), false);
    assert.equal(await page.locator("#performance-sync").isDisabled(), true);
    await page.locator("#research-ready").filter({ hasText: "新账号的正文状态" }).waitFor();
    releaseResearch();
    await oldResearchReleased;
    const freshResearch = page.waitForResponse((response) => response.url().endsWith("/api/creator/research-state"));
    await page.locator("#research-refresh").click();
    await freshResearch;
    assert.equal(await page.locator("#research-ready").textContent(), "新账号的正文状态");
    assert.equal(await page.locator("#creator-positioning-status").textContent(), "尚未生成定位");
    assert.equal(await page.locator("#peer-content").textContent(), "");
    assert.equal(await page.locator("#creator-positioning-evidence-content a").count(), 0);
    assert.equal(await page.locator("#creator-positioning-discover").isDisabled(), true);
    await page.locator("#sample-controls > summary").click();
    releasePerformance();
    await oldPerformanceReleased;
    // A fresh request after the old response also detects a stuck loading flag.
    const freshPerformance = page.waitForResponse((response) => response.url().endsWith("/api/creator/performance"));
    await page.locator("#performance-refresh").click();
    await freshPerformance;
    assert.equal((await page.locator("#performance-post-content").textContent()).includes(post.title), false);
    assert.match(await page.locator("#draft-result").textContent(), /账号已切换/);
    assert.equal(await page.locator("#draft-body").inputValue(), "先选择实际案例，再演示具体步骤。");

    // Saving once enables server automation; reads never dispatch a paid run.
    await page.locator("#tools-toggle").click();
    await page.locator("#sample-controls > summary").click();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    await page.locator("#research-refresh").click();
    await page.getByText("本次选中 11 篇，其中 5 篇有正文。", { exact: false }).waitFor();
    assert.match(await page.locator("#research-sampling-plan").textContent(), /最近 5 篇.*最多 2 篇.*最多 11 篇/);
    assert.match(await page.locator("#research-revision-targets").textContent(), /改稿目标：2 篇/);
    assert.match(await page.locator("#research-title-groups-summary").textContent(), /12 个标题、5 个规则组/);
    assert.match(await page.locator("#research-title-groups-content").textContent(), /本次选中 5 篇.*标题线索不足.*省略 2 组/);
    assert.match(await page.locator("#research-sample-list").textContent(), /选中理由：历史标题分组代表.*标题分组：工具实践/);
    assert.equal(await page.locator("#research-sample-list .sample-row").count(), 11);
    assert.equal(await page.locator("#research-title-groups-content img").count(), 0);
    const peerSampleText = await page.locator("#research-sample-list .sample-row").nth(7).textContent();
    assert.match(peerSampleText, /近期活跃同行正文对照/);
    assert.equal(peerSampleText.includes("标题分组：未提供"), false);
    assert.match(await page.locator("#research-disclosure").textContent(), /历史标题分组摘要.*最多 12 组/);
    assert.equal(await page.locator("#model-base-field").isVisible(), false);
    assert.equal(await page.locator("#model-provider").inputValue(), "");
    assert.equal(await page.locator("#model-name").inputValue(), "");
    assert.equal(await page.locator("#model-key").isDisabled(), true);
    assert.equal(await page.locator("#model-settings").evaluate((element) => element.tagName), "SECTION");
    assert.equal(await page.locator("#tools-toggle").getAttribute("aria-expanded"), "false");
    assert.doesNotMatch((await page.locator("summary").allTextContents()).join(" "), /公开数据覆盖与观察口径|最近两篇的统计线索|数据设置与采集状态|数据时间与比较口径|资料与调试|数据补充与分析范围/);
    assert.ok(await page.evaluate(() => document.getElementById("model-settings").compareDocumentPosition(document.getElementById("research")) & Node.DOCUMENT_POSITION_FOLLOWING));
    assert.ok(await page.evaluate(() => document.getElementById("research").compareDocumentPosition(document.getElementById("performance")) & Node.DOCUMENT_POSITION_FOLLOWING));
    await page.locator("#model-save").click();
    assert.equal(writes.filter((url) => url.endsWith("/model-settings")).length, 0);
    await page.locator("#research-strategy").selectOption("recent");
    await page.waitForFunction(() => !document.getElementById("research-strategy").disabled);
    assert.equal(researchFixture.strategy, "recent");
    assert.match(await page.locator("#research-sampling-plan").textContent(), /最近最多 5 篇.*日期不足.*最多 9 篇/);
    assert.equal(await page.locator("#research-sample-list .sample-row").count(), 9);
    assert.match(await page.locator("#research-revision-targets").textContent(), /改稿目标：2 篇/);
    assert.match(await page.locator("#research-title-groups-content").textContent(), /工具实践 · 3 篇 · 本次选中 0 篇/);
    recentOwnLimit = 4;
    const selectionCount = writes.filter((url) => url.endsWith("/research-select")).length;
    await page.locator("#research-resample").click();
    await page.waitForFunction(() => !document.getElementById("research-resample").disabled);
    assert.equal(writes.filter((url) => url.endsWith("/research-select")).length, selectionCount + 1);
    assert.equal(await page.locator("#research-sample-list .sample-row").count(), 8);
    assert.match(await page.locator("#research-ready").textContent(), /只有 4 篇有可靠日期/);
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    assert.equal(writes.filter((url) => url.endsWith("/research-prepare")).length, 0);
    await page.locator("#model-provider").selectOption("deepseek");
    assert.equal(await page.locator("#model-name").inputValue(), "");
    assert.equal(await page.locator("#model-key").getAttribute("required") !== null, true);
    await page.locator("#model-key").fill("fixture-key-not-real");
    await page.locator("#model-save").click();
    assert.equal(writes.filter((url) => url.endsWith("/model-settings")).length, 0);
    const catalogHeld = new Promise((resolve) => { notifyCatalogHeld = resolve; });
    holdNextCatalog = true;
    await page.locator("#model-catalog").click();
    await catalogHeld;
    for (const id of ["model-provider", "model-name", "model-key", "model-save", "model-catalog"]) assert.equal(await page.locator(`#${id}`).isDisabled(), true);
    releaseCatalog();
    await page.getByText("已读取 2 个可选模型", { exact: false }).waitFor();
    assert.equal(catalogPayloads[0].provider, "deepseek");
    assert.equal(catalogPayloads[0].model, undefined);
    assert.equal(await page.locator("#model-name").inputValue(), "");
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
    assert.equal(await page.locator("#model-form").isVisible(), true);
    assert.match(await page.locator("#model-settings-summary").textContent(), /密钥已保存在本机/);
    await page.locator("#model-test").click();
    await page.getByText("模型连接测试成功", { exact: false }).waitFor();
    assert.equal(writes.filter((url) => url.endsWith("/model-settings")).length, 1);
    assert.equal(await page.evaluate(() => window.testTimeouts.filter((delay) => delay === 90000).length), 4);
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
    researchFixture.core_positioning = { ...readyCore, status: "outdated", positioning: { ...readyCore.positioning, summary: "历史定位：过去的个人实践记录", expression_style: null }, publication: { post_count: 7, known_date_count: 0, unknown_date_count: 7 }, sources: readyCore.sources.map((source) => ({ ...source, published_at: null })), discovery: { status: "waiting_positioning", queries: [], message: "重新分析核心定位后再寻找同行" } };
    researchFixture.job = { ...researchFixture.job, status: "complete", prompt_version: "6", report: { ...reportFixture, prompt_version: "6", legacy_format: true } };
    await page.locator("#research-refresh").click();
    await page.getByText("旧版报告，需要重新生成", { exact: true }).waitFor();
    assert.equal(await page.locator(".research-positioning").count(), 1);
    assert.equal(await page.locator("#creator-positioning-summary").textContent(), "历史定位：过去的个人实践记录");
    assert.equal(await page.locator("#creator-positioning-discover").isDisabled(), true);
    assert.equal(await page.locator(".research-revision").count(), 0);
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    researchFixture.core_positioning = readyCore;
    researchFixture.job = { ...researchFixture.job, prompt_version: "8", stale: true, report: reportFixture };
    researchFixture.automation = { status: "complete", message: "首轮报告完成" };
    await page.locator("#research-refresh").click();
    await page.getByText("深度测试：具体任务里的工具实测", { exact: true }).waitFor();
    assert.match(await page.locator("#research-status").textContent(), /样本或模型已更新.*上次报告/);
    assert.match(await page.locator("#research-report").textContent(), /受众假设，需用实际浏览和互动反馈验证/);
    assert.match(await page.locator("#research-report").textContent(), /建议稿，不代表已经发生的真实经历/);
    assert.match(await page.locator("#research-report").textContent(), /本报告冻结的标题分组选样范围.*本次选中 5 篇/);
    assert.equal(await page.locator(".research-revision").count(), 2);
    assert.deepEqual(await page.locator(".research-revision").evaluateAll((cards) => cards.map((card) => card.querySelectorAll(".research-change").length)), [3, 1]);
    const revisionSurfaces = await page.locator(".research-revision").evaluateAll((cards) => cards.map((card) => ({
      hasTint: getComputedStyle(card).backgroundColor !== "rgba(0, 0, 0, 0)",
      sharedSurface: [...card.querySelectorAll(".research-change")].every((change) => {
        const style = getComputedStyle(change);
        return style.backgroundColor === "rgba(0, 0, 0, 0)" && parseFloat(style.borderTopWidth) > 0;
      }),
    })));
    assert.ok(revisionSurfaces.every(({ hasTint, sharedSurface }) => hasTint && sharedSurface));
    assert.equal(await page.locator(".research-own-evidence").evaluate((element) => element.open), false);
    assert.equal(await page.locator(".research-peers > .research-work > h4").textContent(), "测试同行");
    assert.match(await page.locator(".research-peers").textContent(), /仅作写法参照.*入选理由/);
    assert.equal(await page.locator(".research-excluded-peers").evaluate((element) => element.open), false);
    assert.equal(await page.getByRole("heading", { name: "机构候选", exact: true }).isVisible(), false);
    assert.match(await page.locator(".research-peers").textContent(), /尚未找到定位相近的账号/);
    assert.match(await page.locator(".research-revision").first().textContent(), /为什么改.*同行怎么做.*这样做的优势.*预期收益.*如何验证/);
    assert.ok(await page.evaluate(() => document.querySelector(".research-positioning").compareDocumentPosition(document.querySelector(".research-peers")) & Node.DOCUMENT_POSITION_FOLLOWING));
    assert.equal(await page.locator("#account .research-positioning").count(), 1);
    assert.doesNotMatch(await page.locator("#creator-positioning").textContent(), /创作者身份|内容主线|主要服务谁|定位样本发稿范围|报告生成时间/);
    assert.equal(await page.locator("#similar-creators .research-peers").count(), 0);
    assert.equal(await page.locator("#recent-revisions .research-revision").count(), 2);
    assert.match(await page.locator("#creator-positioning-evidence-content").textContent(), /发稿时间：日期未知/);
    assert.equal(await page.locator("#creator-positioning-queries").count(), 0);
    await discoverByPositioning();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    assert.equal(await page.locator("#creator-positioning img, #creator-positioning-queries img").count(), 0);
    assert.equal(await page.locator(".research-revision .research-change").first().isVisible(), false);
    await page.locator(".research-revision").first().getByText("展开改写参考与发布实验").click();
    assert.equal(await page.getByRole("heading", { name: "开头建议稿", exact: true }).count(), 1);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await page.setViewportSize({ width: 1280, height: 1000 });
    assert.equal(await page.locator("#research-report img").count(), 0);
    assert.equal(await page.locator('#research-report a[href*="malicious"]').count(), 0);
    assert.ok(await page.locator('#research-report a[href^="https://www.xiaohongshu.com/"]').count() > 0);
    await page.locator("#account").screenshot({ path: path.join(output, "core-positioning-test.png") });
    await page.locator("#recent-revisions").screenshot({ path: path.join(output, "deep-report-test.png") });
    // A peer citation failure must not hide independently validated core positioning.
    researchFixture.job = { ...researchFixture.job, id: "partial-report", stale: false, report: { ...reportFixture, partial: true, peers: [], revisions: [], own_content: [], limitations: ["同行引用校验未通过，其余结果等待重试"] } };
    await page.locator("#research-refresh").click();
    await page.locator("#research-status").filter({ hasText: "核心定位已生成，同行比较与改稿未通过校验" }).waitFor();
    assert.match(await page.locator("#automation-status").textContent(), /待手动重试/);
    assert.equal(await page.locator("#creator-positioning-summary").textContent(), readyCore.positioning.summary);
    assert.equal(await page.locator("#creator-positioning-discover").isDisabled(), false);
    assert.equal(await page.locator(".research-revision, .research-peers").count(), 0);
    for (const id of ["research-peer-report", "research-report"]) {
      assert.match(await page.locator(`#${id}`).textContent(), /未通过校验.*手动重试分析/);
      assert.doesNotMatch(await page.locator(`#${id}`).textContent(), /尚未找到|无可确认发布时间/);
      assert.equal(await page.locator(`#${id} a`).getAttribute("href"), "#model-settings");
    }
    assert.equal(await page.locator("#research-run").textContent(), "手动重试分析");
    assert.equal(await page.locator("#research-run").isDisabled(), false);
    await page.locator("#research-refresh").click();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    researchFixture.job = { ...researchFixture.job, id: "complete-report-again", report: reportFixture };
    await page.locator("#research-refresh").click();
    await page.locator("#research-status").filter({ hasText: "深度报告已生成" }).waitFor();
    // Saving the same configuration accurately reports idempotent complete/failed states.
    saveAutomationStatus = "complete";
    await page.locator("#model-save").click();
    await page.locator("#model-status").filter({ hasText: "首轮分析已完成；保存不会重复生成" }).waitFor();
    saveAutomationStatus = "failed";
    await page.locator("#model-save").click();
    await page.locator("#model-status").filter({ hasText: "保存不会自动重试" }).waitFor();
    assert.equal(writes.filter((url) => url.endsWith("/research-run")).length, 0);
    researchFixture.automation = { status: "complete", message: "首轮报告完成" };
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

    // A configured model stays visible; its fields open on demand.
    await page.reload();
    await page.locator("#model-settings-summary").filter({ hasText: "密钥已保存在本机" }).waitFor();
    assert.equal(await page.locator("#model-form").isVisible(), false);
    await page.locator("#model-options > summary").click();
    assert.equal(await page.locator("#model-form").isVisible(), true);
    assert.equal(await page.locator("#model-provider").inputValue(), "deepseek");
    assert.equal(await page.locator("#model-name").inputValue(), "deepseek-flash");
    assert.equal(await page.locator("#model-key").inputValue(), "");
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
