// Pure presentation tests: no browser, network, real account or UI automation.
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const path = require('node:path');
(async () => {
  const view = await import(pathToFileURL(path.resolve(__dirname, '../src/rednote_creator/web/performance-view-model.js')));
  const { requestJson } = await import(pathToFileURL(path.resolve(__dirname, '../src/rednote_creator/web/api.js')));
  const originalFetch = globalThis.fetch; const requests = [];
  globalThis.fetch = async (url, options) => { requests.push({ url, options }); return { ok: true, json: async () => ({ ok: true }) }; };
  try {
    const query = '/creator/performance?period_start=2026-11-01&period_end=2026-11-30';
    assert.deepEqual(await requestJson(query), { ok: true });
    assert.equal(requests[0].url, `/api${query}`);
    assert.equal(requests[0].options.method, 'GET');
    assert.equal(requests[0].options.mode, 'same-origin');
    assert.equal(requests[0].options.credentials, 'omit');
    await requestJson('/creator/performance?period_end=2028-02-29&period_start=2028-02-01');
    await requestJson('/creator/performance');
    await requestJson('/creator/model-test', { method: 'POST', body: '{}' });
    assert.equal(requests[3].options.headers['X-RedNoteCreator'], '1');
    const sent = requests.length;
    for (const invalid of [
      'https://example.test/creator/performance?period_start=2026-11-01&period_end=2026-11-30',
      '//example.test/creator/performance', '/creator/../performance',
      '/creator/research-state?period_start=2026-11-01&period_end=2026-11-30',
      '/creator/performance?period_start=2026-11-01',
      '/creator/performance?period_start=2026-02-30&period_end=2026-03-01',
      '/creator/performance?period_start=2026-12-01&period_end=2026-11-30',
      `${query}&redirect=https://example.test`, `${query}&period_start=2026-11-01`, `${query}#fragment`,
    ]) await assert.rejects(requestJson(invalid), /Invalid workspace API path/);
    await assert.rejects(requestJson(query, { method: 'POST', body: '{}' }), /Invalid workspace API path/);
    assert.equal(requests.length, sent, 'Rejected routes must never reach fetch');
  } finally { globalThis.fetch = originalFetch; }
  assert.equal(view.metricValue('views', null), '未采集');
  assert.equal(view.metricValue('views', undefined), '未采集');
  assert.equal(view.metricValue('views', 0), '0');
  assert.equal(view.metricValue('cover_ctr', 0.146), '14.6%');
  assert.equal(view.metricValue('avg_watch_seconds', 8.5), '8.5 秒');
  assert.equal(view.metricValue('views', NaN), '未采集');
  assert.equal(view.milestoneLabel({ status: 'pending' }), '尚未到观察窗口');
  assert.equal(view.milestoneLabel({ status: 'missing' }), '该时点未采集');
  assert.notEqual(view.milestoneLabel({ status: 'partial' }), view.milestoneLabel({ status: 'available' }));
  assert.match(view.metricBasis({ value: 28, cadence: 'daily', as_of: null }), /每日更新.*截止时间未知/);
  assert.match(view.metricBasis({ value: 28, cadence: 'realtime', as_of: '2026-12-02T08:00:00Z', age_hours: 25.5 }), /实时更新.*25.5 小时/);
  assert.equal(view.timeLabel('broken'), '时间未知');
  assert.equal(view.timeLabel('2026-12-01'), '2026-12-01');
  assert.equal(view.syncLabel({}), '先连接自己的账号。');
  assert.match(view.syncLabel({ owner_id: 'synthetic', enabled: true }), /尚未确认/);
  assert.match(view.syncLabel({ owner_id: 'synthetic', enabled: true, dashboard_display_name: 'fixture' }), /尚未确认/);
  assert.match(view.syncLabel({ owner_id: 'synthetic', enabled: false, dashboard_display_name: 'fixture', dashboard_account_number: '123' }), /暂停/);
  assert.match(view.syncLabel({ owner_id: 'synthetic', enabled: true, dashboard_display_name: 'fixture', dashboard_account_number: '123', status: 'ok' }), /已保存/);
  assert.match(view.coverageLabel([{ published_at: '2026-11-25T16:30:00Z', source: 'creator_export' }, { published_at: null }]), /2 篇已保存.*2026-11-26.*1 篇日期未知.*后台导出.*不代表账号全量/);
  assert.match(view.coverageLabel([]), /0 篇已保存/);
  assert.equal(view.conversionValue({ status: 'excluded', per_1000: null }), '待核实');
  assert.equal(view.conversionValue({ status: 'pending', per_1000: null }), '尚未到观察窗口');
  assert.equal(view.conversionValue({ status: 'available', per_1000: 0 }), '0');
  assert.equal(view.conversionValue({ status: 'available', per_1000: 1.234 }), '1.23');
  assert.equal(view.conversionValue({ status: 'available', per_1000: null }), '待核实');
  assert.match(view.conversionBasis({ status: 'excluded', reason: '两项指标截止时间未对齐' }), /截止时间未对齐/);
  assert.match(view.conversionBasis({ status: 'available', per_1000: 2, attributed_follows: 4, impressions: 2000, as_of: '2026-12-02T08:00:00Z', age_hours: 25 }), /4 个归因关注.*2,000 次曝光.*稿龄 25.0 小时/);
  assert.equal(view.conversionSummaryValue({ valid_count: 0, weighted_per_1000: null }, 'weighted_per_1000'), '待核实');
  assert.equal(view.conversionSummaryValue({ valid_count: 3, weighted_per_1000: 0 }, 'weighted_per_1000'), '0');
  const posts = [
    { note_id: 'one', topic: '工作日记', content_type: 'image', metrics: { views: { value: 0 } }, milestones: { '1': { status: 'missing', metrics: {} }, '3': { status: 'partial', metrics: { views: { value: 10 } } }, '7': { status: 'pending', metrics: {} } }, conversion: { current: { status: 'available', per_1000: 0 } } },
    { note_id: 'two', topic: '生活', content_type: 'video', metrics: { views: { value: 50 } }, milestones: {} },
    { note_id: 'private', topic: '生活', content_type: 'video', visibility: 'private', metrics: { views: { value: 999 } } },
  ];
  assert.equal(view.comparisonRows({ posts }).length, 2);
  assert.deepEqual(view.comparisonRows({ posts }, { contentType: 'video' }).map((row) => row.post.note_id), ['two']);
  assert.equal(view.comparisonRows({ posts }, { topic: '工作日记' })[0].metrics.views.value, 0);
  assert.equal(view.comparisonRows({ posts }, { topic: '工作日记', window: '1' })[0].missing, '该时点未采集');
  assert.equal(view.comparisonRows({ posts }, { topic: '工作日记', window: '7' })[0].missing, '尚未到观察窗口');
  assert.equal(view.comparisonRows({ posts }, { topic: '工作日记', window: '3' })[0].missing, '该时点未采集');
  assert.deepEqual(view.comparisonRows({ posts, comparison: { posts: [] } }), []);
  assert.equal(view.comparisonRows({ posts, comparison: { posts: [posts[0]] } })[0].conversion.per_1000, 0);
  assert.match(view.totalBasis({ count: 2, missing_count: 1, as_of: null, mixed_cutoffs: true }), /2 篇有值.*1 篇缺失.*未对齐/);
  assert.equal(view.changeValue('views', { count: 0, delta: 50 }), '不可比');
  assert.equal(view.changeValue('views', { count: 1, delta: null }), '不可比');
  assert.equal(view.changeValue('views', { count: 1, delta: 0 }), '0');
  assert.equal(view.changeValue('views', { count: 1, delta: -5 }), '-5');
  assert.equal(view.changeValue('views', { count: 1, delta: 5 }), '+5');
  console.log('Performance presentation checks passed: historical comparisons, filters, missing milestones, fixed-sample changes and source scope.');
})().catch((error) => { console.error(error); process.exitCode = 1; });
