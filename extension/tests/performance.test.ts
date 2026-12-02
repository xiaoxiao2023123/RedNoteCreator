import test from 'node:test';
import assert from 'node:assert/strict';
import { accountNumber, accountPeriod, assertIdentity, cardValue, dashboardName, metricValue, parseRows, parseValue, publishedTime, shanghaiDate } from '../src/performance.ts';

test('dashboard parsing preserves zero and unknown metrics with independent clocks', () => {
  const now = '2026-12-02T10:00:00Z';
  const posts = parseRows(['笔记基础信息', '曝光', '观看', '封面点击率', '点赞', '收藏', '人均观看时长'], [{ cells: ['一篇合成稿\n发布于2026-12-01 22:10', '1,200', '200', '10.50%', '0', '-', '28s'], detail_url: '/statistics/note-detail?noteId=synthetic123' }], now);
  assert.equal(posts.length, 1);
  const post = posts[0]!;
  assert.equal(post.note_id, 'synthetic123'); assert.equal(post.title, '一篇合成稿');
  assert.equal(post.published_at, '2026-12-01T22:10:00+08:00');
  assert.equal(post.metrics.likes?.value, 0); assert.equal(post.metrics.collects, undefined);
  assert.deepEqual(post.metrics.impressions, { value: 1200, cadence: 'daily', as_of: '2026-12-01T23:59:59+08:00' });
  assert.equal(post.metrics.views?.as_of, now); assert.equal(post.metrics.cover_ctr?.value, 0.105);
  assert.deepEqual(post.metrics.avg_watch_seconds, { value: 28, cadence: 'daily', as_of: null });
  assert.equal(post.content_type, 'unknown', 'do not assume every note is an image');
});
test('missing date/title is never invented and IDs must come from the creator host', () => {
  const heads = ['笔记基础信息', '观看'];
  assert.deepEqual(parseRows(heads, [{ cells: ['无日期', '5'] }], new Date().toISOString()), []);
  const row = { cells: ['有日期 发布于2026-01-01 12:00', '5'], detail_url: 'https://evil.example/?noteId=forged' };
  assert.equal(parseRows(heads, [row], new Date().toISOString())[0]!.note_id, undefined);
  assert.throws(() => parseRows(['changed'], [], new Date().toISOString()), /headers_changed/);
});
test('identity comes only from the header and requires exact confirmed name', () => {
  const page = '创作服务平台\n合成作者\n发布笔记\n笔记数据';
  assert.equal(dashboardName(page), '合成作者'); assertIdentity(page, '合成作者');
  assert.throws(() => assertIdentity(page, '同名其他作者'), /account_mismatch/);
  assert.throws(() => assertIdentity('发布笔记\n合成作者\n笔记数据', '合成作者'), /account_mismatch/);
  assert.equal(accountNumber('小红书账号: synthetic_123'), 'synthetic_123');
  assert.equal(accountNumber('账号: other'), null);
});
test('account periods use explicit reporting labels and handle year crossing', () => {
  assert.deepEqual(accountPeriod('统计周期 11-25 至 12-01\n最新笔记2026-11-20', new Date('2026-12-02T10:00:00Z')), { period_start: '2026-11-25', period_end: '2026-12-01' });
  assert.deepEqual(accountPeriod('统计周期 12-26 至 01-01', new Date('2027-01-02T10:00:00Z')), { period_start: '2026-12-26', period_end: '2027-01-01' });
  assert.equal(accountPeriod('近7日 最新笔记2026-11-20', new Date('2026-12-02')), null);
  assert.equal(accountPeriod('统计周期 11-10 至 11-13', new Date('2026-12-02')), null);
  assert.equal(accountPeriod('统计周期 12-03 至 12-09', new Date('2026-12-02')), null);
});
test('card parsing cannot confuse relative change with actual values', () => {
  assert.equal(cardValue('曝光数\n322\n环比\n-5%', '曝光数'), 322);
  assert.equal(cardValue('净涨粉\n-1\n环比\n-', '净涨粉', true), -1);
  assert.equal(cardValue('新增关注\n0\n环比\n-', '新增关注'), 0);
  assert.equal(cardValue('曝光数\n环比\n-5%', '曝光数'), null);
  assert.equal(cardValue('曝光数 322 观看数 53', '曝光数'), null);
});
test('dates and numbers retain missing values and Shanghai midnight boundaries', () => {
  assert.equal(shanghaiDate(new Date('2026-12-01T16:01:00Z')), '2026-12-02');
  assert.equal(metricValue('comments', 0, '2026-12-02T00:00:00Z').as_of, null);
  assert.equal(parseValue('暂无'), null); assert.equal(parseValue('1万'), null);
  assert.equal(parseValue('0'), 0); assert.equal(parseValue('12%', true), 0.12);
  assert.equal(publishedTime('日期未知'), null);
});
test('bounded page fallback requires one unambiguous count before its own change label', async () => {
  const { cardValueFromPage } = await import('../src/performance.ts');
  assert.equal(cardValueFromPage('数据\n曝光数\n322\n环比\n-5%\n观看数\n53\n环比\n+1%', '观看数'), 53);
  assert.equal(cardValueFromPage('观看数\n环比\n+1%', '观看数'), null);
  assert.equal(cardValueFromPage('观看数 53 环比 +1%\n观看数 2 环比 +100%', '观看数'), null);
});

test('page identity ignores realtime counter updates and access URL noise', async () => {
  const { pageIdentity } = await import('../src/performance.ts');
  const headers = ['笔记基础信息', '观看'];
  const first = [{ cells: ['合成稿 发布于2026-12-01 12:00', '10'] }];
  assert.equal(pageIdentity(headers, first), pageIdentity(headers, [{ cells: [first[0]!.cells[0]!, '11'] }]));
  assert.notEqual(pageIdentity(headers, first), pageIdentity(headers, [{ cells: ['另篇稿 发布于2026-12-01 12:00', '10'] }]));
  assert.equal(
    pageIdentity(headers, [{ cells: ['合成稿', '10'], detail_url: '/statistics/note-detail?noteId=synthetic&tracking=old' }]),
    pageIdentity(headers, [{ cells: ['合成稿改名', '20'], detail_url: '/statistics/note-detail?tracking=new&noteId=synthetic' }]),
  );
});
test('invalid calendar dates are rejected rather than normalized into another date', () => {
  assert.equal(publishedTime('发布于2026-02-30 12:00'), null);
  assert.equal(publishedTime('发布于2026-01-01 24:10'), null);
  assert.equal(publishedTime('发布于2028-02-29 12:34:56'), '2028-02-29T12:34:56+08:00');
});
