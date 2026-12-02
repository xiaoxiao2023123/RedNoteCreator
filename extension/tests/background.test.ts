import test from 'node:test';
import assert from 'node:assert/strict';

const tick = (): Promise<void> => new Promise(resolve => setImmediate(resolve));
async function until(predicate: () => boolean): Promise<void> {
  for (let i = 0; i < 100; i++) { if (predicate()) return; await tick(); }
  assert.ok(predicate(), 'background did not reach expected state');
}
function chromeStub(data: Record<string, unknown>) {
  const removed: number[] = [];
  const created: unknown[] = [];
  const alarms: Array<{name: string; when?: number; periodInMinutes?: number}> = [];
  const listeners: Record<string, (...args: any[]) => any> = {};
  const chrome = {
    storage: { local: {
      async get(key: string) { return structuredClone({ [key]: data[key] }); },
      async set(value: Record<string, unknown>) { Object.assign(data, structuredClone(value)); },
      async remove(key: string) { delete data[key]; },
    } },
    tabs: {
      async create(value: unknown) { created.push(value); return { id: 8 }; },
      async get() { return { id: 8, status: 'complete' }; },
      async remove(id: number) { removed.push(id); },
      async sendMessage(_id: number, message: any) { return { task_id: message.task.id, status: 'ok', notes: [] }; },
    },
    alarms: { create(name: string, options: { when?: number; periodInMinutes?: number }) { alarms.push({ name, ...options }); }, onAlarm: { addListener(fn: (...args: any[]) => any) { listeners.alarm = fn; } } },
    runtime: {
      getURL(path: string) { return 'chrome-extension://test/' + path; },
      getManifest() { return { version: '0.4.0' }; },
      onInstalled: { addListener() {} }, onStartup: { addListener() {} },
      onMessage: { addListener(fn: (...args: any[]) => any) { listeners.message = fn; } },
    },
  };
  return { chrome, removed, created, listeners, alarms };
}

test('failed task receipts survive and are retried before claiming another task', async () => {
  const data: Record<string, any> = {};
  const stub = chromeStub(data);
  const oldChrome = globalThis.chrome; const oldFetch = globalThis.fetch;
  globalThis.chrome = stub.chrome as unknown as typeof chrome;
  const paths: string[] = [];
  let resultAttempts = 0; let claims = 0;
  globalThis.fetch = async (input, init) => {
    const url = new URL(String(input)); if (url.pathname === '/api/creator/performance-sync') return new Response(null, { status: 204 }); paths.push(url.pathname);
    if (url.pathname === '/api/tasks/next') assert.equal(url.searchParams.get('capabilities'), 'detail,performance');
    assert.equal((init?.headers as Record<string, string>)['X-RedNoteCreator'], '1');
    if (url.pathname === '/api/tasks/result') {
      resultAttempts++;
      if (resultAttempts === 1) throw new Error('offline');
      return Response.json({ ok: true });
    }
    if (url.pathname === '/api/tasks/next' && claims++ === 0) return Response.json({ id: 't1', type: 'creator', creator_url: 'https://www.xiaohongshu.com/user/profile/owner' });
    return new Response(null, { status: 204 });
  };
  try {
    await import('../src/background.ts?outbox');
    await until(() => resultAttempts === 1);
    await tick();
    assert.equal(data.pending_results.length, 1);
    assert.equal(data.pending_results[0].result.task_id, 't1');
    assert.deepEqual(stub.removed, [8]);
    assert.equal(data.active_task, undefined);
    stub.listeners.alarm!({ name: 'rednote-creator-poll' });
    await until(() => resultAttempts === 2 && data.pending_results.length === 0);
    assert.deepEqual(paths.slice(0, 4), ['/api/tasks/next', '/api/tasks/result', '/api/tasks/result', '/api/tasks/next']);
    assert.equal(stub.created.length, 1);
  } finally { globalThis.chrome = oldChrome; globalThis.fetch = oldFetch; }
});

test('worker restart reports interrupted tasks and removes only its own stored tab', async () => {
  const data: Record<string, any> = { active_task: { task: { id: 'old', type: 'search', keyword: 'AI' }, tab_id: 19, backend_url: 'http://127.0.0.1:18421' } };
  const stub = chromeStub(data); const oldChrome = globalThis.chrome; const oldFetch = globalThis.fetch;
  globalThis.chrome = stub.chrome as unknown as typeof chrome;
  let receipt: any;
  globalThis.fetch = async (input, init) => {
    if (String(input).endsWith('/api/tasks/result')) { receipt = JSON.parse(String(init?.body)); return Response.json({ ok: true }); }
    return new Response(null, { status: 204 });
  };
  try {
    await import('../src/background.ts?recovery');
    await until(() => !!receipt && data.pending_results.length === 0);
    assert.equal(receipt.error, 'extension_worker_restarted');
    assert.equal(receipt.task_id, 'old');
    assert.deepEqual(stub.removed, [19]);
    assert.equal(stub.created.length, 0);
    assert.equal(data.active_task, undefined);
  } finally { globalThis.chrome = oldChrome; globalThis.fetch = oldFetch; }
});

test('task completion schedules the exact server wait and exposes it to the popup', async () => {
  const data: Record<string, any> = {};
  const stub = chromeStub(data); const oldChrome = globalThis.chrome; const oldFetch = globalThis.fetch;
  globalThis.chrome = stub.chrome as unknown as typeof chrome;
  let claims = 0;
  globalThis.fetch = async input => {
    if (new URL(String(input)).pathname === '/api/tasks/next') {
      if (claims++ === 0) return Response.json({ id: 'scheduled', type: 'search', keyword: 'public topic' });
      return new Response(null, { status: 204, headers: { 'Retry-After': '17' } });
    }
    return Response.json({ ok: true });
  };
  try {
    const before = Date.now();
    await import('../src/background.ts?scheduling');
    await until(() => stub.alarms.length === 1);
    const alarm = stub.alarms[0]!;
    assert.equal(claims, 2, 'query remaining server wait immediately after completion');
    assert.equal(alarm.periodInMinutes, undefined, 'no fixed-minute rounding');
    assert.ok(alarm.when! >= before + 17000 && alarm.when! <= Date.now() + 17000);
    const status = await new Promise<any>(resolve => {
      stub.listeners.message!({ type: 'GET_STATUS' }, { url: 'chrome-extension://test/popup/popup.html' }, resolve);
    });
    assert.equal(status.next_poll_at, alarm.when);
    assert.equal(status.waiting_reason, 'server_wait');
    assert.ok(status.last_poll_at >= before);
    assert.equal(status.extension_version, '0.4.0');
    assert.deepEqual(status.capabilities, ['detail', 'performance']);
    assert.equal(status.collector, null, 'an older health response is not a capability match');
    stub.listeners.alarm!({ name: 'rednote-creator-poll' });
    await until(() => stub.alarms.length === 2);
    assert.equal(claims, 2, 'an early alarm does not bypass the server wait');
  } finally { globalThis.chrome = oldChrome; globalThis.fetch = oldFetch; }
});

test('background dispatches detail jobs with their token and durably returns detail evidence', async () => {
  const data: Record<string, any> = {};
  const stub = chromeStub(data); const oldChrome = globalThis.chrome; const oldFetch = globalThis.fetch;
  globalThis.chrome = stub.chrome as unknown as typeof chrome;
  const noteId = '1111111111111111aaaaaaaa';
  const target = { id: 'detail-receipt', type: 'detail', note_id: noteId, creator_id: 'author', note_url: `https://www.xiaohongshu.com/explore/${noteId}?xsec_token=public-token`, creator_owner_id: 'owner' };
  let claims = 0; let receipt: any;
  stub.chrome.tabs.sendMessage = async (_id, message) => {
    assert.deepEqual(message.task, target);
    return { task_id: target.id, status: 'ok', notes: [{ note_id: noteId, creator_id: 'author', creator_name: '作者', title: '公开详情', body: '', url: target.note_url, detail_read: true }] };
  };
  globalThis.fetch = async (input, init) => {
    if (new URL(String(input)).pathname === '/api/creator/performance-sync') return new Response(null, { status: 204 });
    assert.equal((init?.headers as Record<string, string>)['X-RedNoteCreator'], '1');
    if (String(input).endsWith('/api/tasks/result')) { receipt = JSON.parse(String(init?.body)); return Response.json({ ok: true }); }
    const claimUrl = new URL(String(input));
    assert.equal(claimUrl.pathname, '/api/tasks/next');
    assert.equal(claimUrl.searchParams.get('capabilities'), 'detail,performance', 'detail jobs require an explicit client capability');
    if (claims++ === 0) return Response.json(target);
    return new Response(null, { status: 204, headers: { 'Retry-After': '60' } });
  };
  try {
    await import('../src/background.ts?detail');
    await until(() => !!receipt && stub.alarms.length === 1);
    const opened = stub.created[0] as { url: string };
    const url = new URL(opened.url);
    assert.equal(url.searchParams.get('xsec_token'), 'public-token');
    assert.equal(url.pathname, `/explore/${noteId}`);
    assert.equal(receipt.notes[0].detail_read, true);
    assert.equal(receipt.notes[0].body, '');
    assert.deepEqual(stub.removed, [8]);
    assert.deepEqual(data.pending_results, []);
  } finally { globalThis.chrome = oldChrome; globalThis.fetch = oldFetch; }
});

test('status reports the running manifest and the observed server capability without inventing it', async () => {
  const stub = chromeStub({});
  const oldChrome = globalThis.chrome; const oldFetch = globalThis.fetch;
  stub.chrome.runtime.getManifest = () => ({ version: '9.8.7' });
  globalThis.chrome = stub.chrome as unknown as typeof chrome;
  let health: Record<string, unknown> = {};
  let offline = false;
  globalThis.fetch = async (input, init) => {
    const url = new URL(String(input));
    if (url.pathname === '/api/creator/performance-sync') return new Response(null, { status: 204 });
    assert.equal((init?.headers as Record<string, string>)['X-RedNoteCreator'], '1');
    if (url.pathname === '/api/health') {
      if (offline) throw new Error('synthetic service offline');
      return Response.json(health);
    }
    assert.equal(url.searchParams.get('capabilities'), 'detail,performance');
    return new Response(null, { status: 204, headers: { 'Retry-After': '60' } });
  };
  const status = () => new Promise<any>(resolve => {
    stub.listeners.message!({ type: 'GET_STATUS' }, { url: 'chrome-extension://test/popup/popup.html' }, resolve);
  });
  try {
    await import('../src/background.ts?diagnostics');
    await until(() => stub.alarms.length === 1);
    const legacy = await status();
    assert.equal(legacy.extension_version, '9.8.7', 'read the actual worker manifest, not a UI constant');
    assert.deepEqual(legacy.capabilities, ['detail', 'performance']);
    assert.equal(legacy.collector, null);

    for (const supportsDetail of [true, false]) {
      const collector = { last_seen_at: '2025-01-01T00:00:00Z', supports_detail: supportsDetail };
      health = { name: 'RedNoteCreator', collector };
      const current = await status();
      assert.equal(current.connected, true);
      assert.deepEqual(current.collector, collector);
    }
    offline = true;
    const unavailable = await status();
    assert.equal(unavailable.connected, false);
    assert.equal(unavailable.collector, null, 'never reuse a stale server declaration after failure');
    assert.match(unavailable.error, /synthetic service offline/);
    assert.equal(unavailable.extension_version, '9.8.7');
    assert.deepEqual(unavailable.capabilities, ['detail', 'performance']);
  } finally { globalThis.chrome = oldChrome; globalThis.fetch = oldFetch; }
});
