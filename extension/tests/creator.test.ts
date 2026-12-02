import test from 'node:test';
import assert from 'node:assert/strict';
import { extractCreatorState, creatorFingerprint, parseCreatorNotification, installCreatorCollector, absoluteTime, profileId, noteId } from '../src/creator.ts';
import { extractXhsSearchResponseNotes } from '../src/search-response.ts';
import { buildStateSnapshot } from '../src/main.ts';

const id = '69c7a7b000000000220030c9';
const url = `https://www.xiaohongshu.com/explore/${id}`;
const profile = 'https://www.xiaohongshu.com/user/profile/owner123';
const post = { noteId: id, title: 'Agent 教程', desc: '真实正文', user: { userId: 'owner123', nickname: '作者' }, time: 1796132223000, type: 'video' };

test('only reliable self identity or own navigation identifies the owner', () => {
  const state = { user: { loggedIn: true, userInfo: { userId: 'owner123' }, userPageData: { basicInfo: { userId: 'peer', nickname: '同名' } } } };
  assert.equal(extractCreatorState(state, profile).profile?.is_self, true);
  assert.equal(extractCreatorState(state, profile).profile?.display_name, '');
  assert.equal(extractCreatorState(state, 'https://www.xiaohongshu.com/user/profile/peer').profile?.is_self, false);
  const noAccount = { user: { loggedIn: true, userPageData: { basicInfo: { userId: 'owner123' } } } };
  assert.equal(extractCreatorState(noAccount, profile).profile?.is_self, false);
  assert.equal(extractCreatorState(noAccount, profile, profile).profile?.is_self, true);
});

test('profile publications retain owner notes and exclude other authors and saved lists', () => {
  const state = { user: { notes: [[post, { ...post, noteId: '1111111111111111aaaaaaaa', user: { userId: 'peer' } }]], saved: [post] } };
  const result = extractCreatorState(state, profile);
  assert.equal(result.posts.length, 1);
  assert.equal(result.posts[0]?.creator_id, 'owner123');
  assert.equal(result.posts[0]?.body, '真实正文');
  assert.equal(result.posts[0]?.published_at, '2026-12-01T13:37:03.000Z');
  assert.equal(extractCreatorState({ user: { saved: [post] } }, profile).posts.length, 0);
});

test('current note comments keep actor, post and event time separate; no fake likes', () => {
  const state = { note: { noteDetailMap: { [id]: { note: post, comments: { list: [
    { id: 'c1', userInfo: { userId: 'fan', nickname: '访客' }, content: '如何复现？', createTime: 1796132223 },
    { id: 'c2', userInfo: { userId: 'fan' }, content: '谢谢', time: '昨天' },
    { id: 'c3', content: '没有可确认的用户ID' },
  ] } } } }, likes: [{ id: 'private-own-like' }] };
  const result = extractCreatorState(state, url, '', '2026-12-02T00:00:00.000Z');
  assert.equal(result.posts.length, 1);
  assert.equal(result.interactions.length, 2);
  assert.equal(result.interactions[0]?.actor_id, 'fan');
  assert.equal(result.interactions[0]?.note_id, id);
  assert.equal(result.interactions[0]?.occurred_at, '2026-12-01T13:37:03.000Z');
  assert.equal(result.interactions[1]?.occurred_at, undefined);
  assert.equal(result.interactions[1]?.observed_at, '2026-12-02T00:00:00.000Z');
  assert.ok(result.interactions.every(event => event.kind === 'comment'));
  assert.equal(extractCreatorState(state, profile).interactions.length, 0);
  const nextObservation = extractCreatorState(state, url, '', '2026-12-03T00:00:00.000Z');
  assert.equal(creatorFingerprint(result), creatorFingerprint(nextObservation));
});

test('URLs must belong to xiaohongshu and timestamps must be absolute', () => {
  assert.equal(profileId('https://evil.test/user/profile/owner123'), '');
  assert.equal(profileId(''), '');
  assert.equal(noteId(`https://evil.test/explore/${id}`), '');
  assert.equal(absoluteTime('昨天'), undefined);
  assert.equal(absoluteTime('12-01'), undefined);
  assert.equal(absoluteTime('2026-12-01T21:37:03+08:00'), '2026-12-01T13:37:03.000Z');
  assert.equal(absoluteTime(Number.NaN), undefined);
});

test('search responses preserve real author identity for peer aggregation', () => {
  const notes = extractXhsSearchResponseNotes({ data: { items: [{ id, note_card: { title: '公开内容', user: { user_id: 'peer123', nickname: '同名作者' } } }] } });
  assert.equal(notes[0]?.creator_id, 'peer123');
  assert.equal(notes[0]?.creator_name, '同名作者');
});

test('state bridge includes current note evidence but excludes arbitrary private trees', () => {
  const state = buildStateSnapshot({ note: { noteDetailMap: { [id]: { note: post } } }, messages: { private: true } });
  assert.ok(state?.note);
  assert.equal(state?.messages, undefined);
});

test('visible like notifications require one unambiguous actor, note and exact own-note action', () => {
  const item = { text: '访客赞了你的笔记', actor_urls: ['https://www.xiaohongshu.com/user/profile/fan'], note_urls: [url] };
  const result = parseCreatorNotification(item, '2026-12-01T00:00:00.000Z');
  assert.equal(result?.kind, 'like');
  assert.equal(result?.actor_id, 'fan');
  assert.equal(result?.occurred_at, undefined);
  assert.equal(parseCreatorNotification({ ...item, text: '你赞了他的笔记' }, ''), null);
  assert.equal(parseCreatorNotification({ ...item, text: '访客赞了你的评论' }, ''), null);
  assert.equal(parseCreatorNotification({ ...item, text: '点赞' }, ''), null);
  assert.equal(parseCreatorNotification({ ...item, actor_urls: [] }, ''), null);
  assert.equal(parseCreatorNotification({ ...item, actor_urls: [...item.actor_urls, profile] }, ''), null);
  assert.equal(parseCreatorNotification({ ...item, note_urls: [] }, ''), null);
  assert.equal(parseCreatorNotification({ ...item, text: '访客收藏了你的笔记' }, '')?.kind, 'favorite');
});

test('collector rereads the final page update received during an in-flight request', async () => {
  const timers = new Map<number, () => void>();
  const listeners = new Map<string, () => void>();
  let timerId = 0;
  const state = { user: { loggedIn: true, userInfo: { userId: 'owner123' }, notes: [post] } };
  const win = {
    location: { href: profile },
    setTimeout: (fn: () => void) => { timers.set(++timerId, fn); return timerId; },
    clearTimeout: (id: number) => { timers.delete(id); },
    addEventListener: (name: string, fn: () => void) => { listeners.set(name, fn); },
  };
  const doc = {
    defaultView: { __INITIAL_STATE__: state },
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: win.addEventListener,
  };
  const oldChrome = globalThis.chrome;
  const sent: Array<{ data: { posts: Array<{ body: string }> } }> = [];
  const acknowledgements: Array<(value: { ok: boolean }) => void> = [];
  globalThis.chrome = { runtime: { sendMessage: (message: typeof sent[number]) => {
    sent.push(message);
    return new Promise(resolve => acknowledgements.push(resolve));
  } } } as unknown as typeof chrome;
  const runTimer = (): void => {
    const [id, fn] = [...timers.entries()][0]!;
    timers.delete(id); fn();
  };
  try {
    installCreatorCollector(win as unknown as Window, doc as unknown as Document);
    runTimer();
    assert.equal(sent.length, 1);
    state.user.notes = [{ ...post, desc: '最后到达的新正文' }];
    listeners.get('scroll')!();
    runTimer();
    assert.equal(sent.length, 1, 'do not overlap requests');
    acknowledgements.shift()!({ ok: true });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(timers.size, 1, 'one pending reread after acknowledging the old snapshot');
    runTimer();
    assert.equal(sent.length, 2);
    assert.equal(sent[1]?.data.posts[0]?.body, '最后到达的新正文');
    acknowledgements.shift()!({ ok: true });
    await new Promise(resolve => setImmediate(resolve));
    listeners.get('scroll')!();
    runTimer();
    assert.equal(sent.length, 2, 'unchanged acknowledged data does not loop');
    assert.equal(timers.size, 0);
  } finally { globalThis.chrome = oldChrome; }
});
