import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeBackend, taskUrl, classifyPageFailure } from '../src/protocol.ts';

test('backend configuration cannot redirect local evidence to external hosts', () => {
  assert.equal(normalizeBackend('http://127.0.0.1:18421/'), 'http://127.0.0.1:18421');
  for (const value of ['https://example.com', 'http://127.0.0.1.evil.test:18421', 'http://user:secret@127.0.0.1:18421', 'http://127.0.0.1:18421/api', 'http://127.0.0.1:18421/?x=1']) {
    assert.throws(() => normalizeBackend(value));
  }
});
test('task navigation is limited to creator profiles and safely encoded keyword searches', () => {
  const url = new URL(taskUrl({ id: 'task1', type: 'search', keyword: 'AI &工作流' }));
  assert.equal(url.hostname, 'www.xiaohongshu.com');
  assert.equal(url.searchParams.get('keyword'), 'AI &工作流');
  assert.throws(() => taskUrl({ id: 't', type: 'creator', creator_url: 'https://evil.test/user/profile/u' }));
  assert.throws(() => taskUrl({ id: 't', type: 'creator', creator_url: 'https://www.xiaohongshu.com/explore/n' }));
  assert.equal(taskUrl({ id: 't', type: 'creator', creator_url: 'https://www.xiaohongshu.com/user/profile/u?xsec_token=a' }), 'https://www.xiaohongshu.com/user/profile/u?xsec_token=a');
});
test('login and risk gates retain distinct causes', () => {
  assert.equal(classifyPageFailure('请先登录'), 'login_required');
  assert.equal(classifyPageFailure('访问过于频繁'), 'rate_limited');
  assert.equal(classifyPageFailure('作品列表'), null);
});
