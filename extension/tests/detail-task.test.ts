import test from 'node:test';
import assert from 'node:assert/strict';
import { executeDetailTask, type DetailPage } from '../src/detail-task.ts';
import { extractCreatorState, extractDetailDom, parseDetailState, type CreatorPost } from '../src/creator.ts';
import { taskUrl, type CollectionTask } from '../src/protocol.ts';
const id = '1111111111111111aaaaaaaa';
const otherId = '2222222222222222bbbbbbbb';
const url = `https://www.xiaohongshu.com/explore/${id}?xsec_token=public-token`;
const task: CollectionTask = { id: 'detail-test', type: 'detail', note_id: id, creator_id: 'author', note_url: url, creator_owner_id: 'owner' };
function post(detail = true): CreatorPost {
  return { note_id: id, creator_id: 'author', creator_name: '作者', title: '教程', body: '正文', url, detail_read: detail };
}
function page(posts: CreatorPost[]): DetailPage {
  return { read: () => posts, currentUrl: () => url, failure: () => null, wait: async () => {} };
}

test('detail URLs bind exact note identity while preserving public access tokens', () => {
  assert.equal(taskUrl(task), url);
  for (const path of ['explore', 'discovery/item', 'search_result']) {
    assert.equal(new URL(taskUrl({ ...task, note_url: `https://www.xiaohongshu.com/${path}/${id}?xsec_token=t` })).searchParams.get('xsec_token'), 't');
  }
  for (const invalid of [
    { note_url: `http://www.xiaohongshu.com/explore/${id}` },
    { note_url: `https://www.xiaohongshu.com:1234/explore/${id}` },
    { note_url: `https://evil.test/explore/${id}` },
    { note_url: `https://user@www.xiaohongshu.com/explore/${id}` },
    { note_url: `https://www.xiaohongshu.com/explore/${id}/extra` },
    { note_id: otherId }, { creator_id: '' },
  ]) assert.throws(() => taskUrl({ ...task, ...invalid }));
});

test('a list card is never detail evidence, including one with a nonempty summary', () => {
  const state = { user: { notes: [{ noteId: id, title: '教程', desc: '卡片摘要', user: { userId: 'author' } }] } };
  const result = extractCreatorState(state, 'https://www.xiaohongshu.com/user/profile/author');
  assert.equal(result.posts[0]?.detail_read, false);
  assert.equal(parseDetailState({ noteCard: { noteId: id, desc: '摘要', user: { userId: 'author' } } }, id, url), null);
  assert.equal(parseDetailState({ note: { noteId: id, title: '只有标题', user: { userId: 'author' } } }, id, url), null);
});

test('loaded captionless detail is explicitly visited without inventing video text', () => {
  const detail = parseDetailState({ note: { noteId: id, user: { userId: 'author' }, type: 'video', desc: '', video: { media: {} } } }, id, url);
  assert.equal(detail?.detail_read, true);
  assert.equal(detail?.body, '');
  assert.equal(detail?.title, '');
  assert.equal(detail?.content_type, 'video');
  assert.equal(parseDetailState({ note: { noteId: otherId, desc: 'wrong', user: { userId: 'author' } } }, id, url), null);
});

test('detail waits for actual detail after feed cards and returns only the requested post', async () => {
  let reads = 0; let waits = 0;
  const fake = page([]);
  fake.read = () => ++reads === 1 ? [post(false)] : [{ ...post(), note_id: otherId }, post()];
  fake.wait = async () => { waits++; };
  const result = await executeDetailTask(task, fake);
  assert.equal(result.status, 'ok');
  assert.equal(result.notes.length, 1);
  assert.equal(result.notes[0]?.note_id, id);
  assert.equal(waits, 1);
});

test('detail rejects mismatched author and redirects rather than attributing them to the request', async () => {
  const wrongAuthor = await executeDetailTask(task, page([{ ...post(), creator_id: 'someone_else' }]));
  assert.equal(wrongAuthor.error, 'detail_creator_identity_mismatch');
  assert.deepEqual(wrongAuthor.notes, []);
  const redirected = page([post()]); redirected.currentUrl = () => `https://www.xiaohongshu.com/explore/${otherId}`;
  assert.equal((await executeDetailTask(task, redirected)).error, 'detail_note_identity_mismatch');
});

test('unloaded detail has a bounded wait and a diagnosable failed receipt', async () => {
  let waits = 0; const fake = page([post(false)]); fake.wait = async () => { waits++; };
  const result = await executeDetailTask(task, fake);
  assert.equal(result.status, 'failed');
  assert.equal(result.error, 'detail_not_loaded');
  assert.equal(waits, 12);
});

test('detail preserves login and risk failures and accepts explicitly empty detail text', async () => {
  const risk = page([]); risk.failure = () => 'rate_limited';
  assert.equal((await executeDetailTask(task, risk)).status, 'rate_limited');
  const login = page([]); login.failure = () => 'login_required';
  assert.equal((await executeDetailTask(task, login)).error, 'login_required');
  const empty = await executeDetailTask(task, page([{ ...post(), body: '' }]));
  assert.equal(empty.status, 'ok');
  assert.equal(empty.notes[0]?.detail_read, true);
  assert.equal(empty.notes[0]?.body, '');
});

test('detail DOM fallback requires note identity, author, and a rendered detail body', () => {
  let declaredId = id; let withBody = true;
  const author = { href: 'https://www.xiaohongshu.com/user/profile/author', textContent: '作者' };
  const container = {
    getAttribute: () => declaredId,
    querySelector(selector: string) {
      if (selector.startsWith('.author-container')) return author;
      if (selector.startsWith('#detail-desc')) return withBody ? { textContent: '' } : null;
      return null;
    },
  };
  const doc = { querySelector(selector: string) { return selector.startsWith('#noteContainer') ? container : null; } } as unknown as Document;
  assert.equal(extractDetailDom(doc, url)?.detail_read, true);
  assert.equal(extractDetailDom(doc, url)?.body, '');
  withBody = false; assert.equal(extractDetailDom(doc, url), null);
  withBody = true; declaredId = otherId; assert.equal(extractDetailDom(doc, url), null);
});
