import test from 'node:test';
import assert from 'node:assert/strict';
const base = 'http://127.0.0.1:18421';
const home = 'https://creator.xiaohongshu.com/new/home';
const notes = 'https://creator.xiaohongshu.com/statistics/data-analysis';
function stub(initial: Record<string, any> = {}) {
  const data = initial; const opened: string[] = []; const removed: number[] = []; let url = '';
  const chrome = {
    permissions: { async contains() { return true; } },
    storage: { local: {
      async get(key: string) { return structuredClone({ [key]: data[key] }); },
      async set(value: any) { Object.assign(data, structuredClone(value)); },
      async remove(key: string) { delete data[key]; },
    } },
    tabs: {
      async create(options: any) { url = options.url; opened.push(url); assert.equal(options.active, false); return { id: 12 }; },
      async update(_id: number, options: any) { url = options.url; return { id: 12, url }; },
      async get() { return { id: 12, status: 'complete', url }; },
      async remove(id: number) { removed.push(id); },
      async sendMessage(_id: number, message: any): Promise<any> {
        assert.equal(message.dashboard_display_name, '合成作者');
        assert.equal(message.dashboard_account_number, 'synthetic');
        if (message.mode === 'account') return { ok: true, dashboard_display_name: '合成作者', dashboard_account_number: 'synthetic', source_url: home, account: null, account_error: 'missing_period' };
        return { ok: true, dashboard_display_name: '合成作者', source_url: notes, observed_at: new Date().toISOString(), posts: [{ title: '合成笔记' }], coverage: { complete: false, pages: 1, collected_posts: 1, expected_posts: 3, errors: ['next_page_unavailable'] } };
      },
    },
  };
  return { chrome, data, opened, removed };
}
const due = { owner_id: 'owner', dashboard_display_name: '合成作者', dashboard_account_number: 'synthetic', enabled: true, due: true };

test('sync checks the bound home identity first, preserves partial notes, and durably retries receipts', async () => {
  const fake = stub(); const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any;
  const calls: Array<[string, any]> = []; let offline = true;
  const request = async (_base: string, path: string, payload?: any) => {
    calls.push([path, payload]);
    if (path.endsWith('performance-sync')) return Response.json(due);
    if (path.endsWith('snapshots') && offline) throw new Error('offline');
    return Response.json({ accepted: 1, rejected: [], complete: false });
  };
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?persist');
    await syncPerformance(request, base, true);
    assert.equal(fake.data.performance_pending.payload.owner_id, 'owner');
    assert.deepEqual(fake.removed, [12]); assert.deepEqual(fake.opened, [home]);
    const payload = fake.data.performance_pending.payload;
    assert.equal(payload.dashboard_account_number, 'synthetic');
    assert.equal(payload.coverage.complete, false);
    assert.ok(payload.coverage.errors.includes('missing_period'));
    offline = false; await syncPerformance(request, base, true);
    assert.equal(fake.data.performance_pending, undefined);
    assert.equal(fake.opened.length, 1, 'receipt retry must not recollect a new snapshot');
    assert.equal(calls.at(-1)![1].status, 'ok');
  } finally { globalThis.chrome = previous; }
});
test('restart closes only its owned dashboard tab before replaying pending data', async () => {
  const payload = { owner_id: 'owner', observed_at: new Date().toISOString(), posts: [] };
  const fake = stub({ performance_pending: { base, payload }, performance_active: { base, owner_id: 'owner', tab_id: 31 } });
  const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any;
  const statuses: string[] = [];
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?restart');
    await syncPerformance(async (_base, path, body: any) => { if (path.endsWith('result')) statuses.push(body.status); return Response.json({ accepted: 1, complete: true }); }, base, true);
    assert.deepEqual(fake.removed, [31]); assert.deepEqual(fake.opened, []);
    assert.equal(fake.data.performance_active, undefined); assert.equal(fake.data.performance_pending, undefined);
    assert.deepEqual(statuses, ['ok']);
  } finally { globalThis.chrome = previous; }
});
test('account mismatch never sends observations and has local polling cooldown', async () => {
  const fake = stub(); const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any;
  fake.chrome.tabs.sendMessage = async () => ({ ok: false, error: 'dashboard_account_number_mismatch' });
  const paths: string[] = []; const errors: any[] = [];
  const request = async (_base: string, path: string, body?: any) => {
    paths.push(path); if (body) errors.push(body); return Response.json(due);
  };
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?mismatch');
    await syncPerformance(request, base, true);
    await syncPerformance(request, base);
    assert.equal(paths.filter(p => p.endsWith('performance-sync')).length, 1);
    assert.equal(paths.filter(p => p.endsWith('snapshots')).length, 0);
    assert.equal(errors[0].status, 'failed'); assert.match(errors[0].error, /account_number_mismatch/);
    assert.deepEqual(fake.removed, [12]);
  } finally { globalThis.chrome = previous; }
});
test('unbound or disabled accounts do not open creator tabs', async () => {
  const fake = stub(); const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any;
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?unbound');
    await syncPerformance(async () => Response.json({ ...due, dashboard_account_number: '' }), base, true);
    await syncPerformance(async () => Response.json({ ...due, enabled: false }), base, true);
    assert.deepEqual(fake.opened, []);
  } finally { globalThis.chrome = previous; }
});
test('rejected stale-owner receipts are quarantined instead of blocking the next account', async () => {
  const fake = stub({ performance_pending: { base, payload: { owner_id: 'old-owner' } } });
  const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any;
  let checkedCurrent = false;
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?quarantine');
    await syncPerformance(async (_base, path) => {
      if (path.endsWith('snapshots')) throw new Error(path + ': HTTP 422');
      checkedCurrent = true; return Response.json({ ...due, enabled: false });
    }, base, true);
    assert.equal(fake.data.performance_pending, undefined);
    assert.equal(fake.data.performance_rejected[0].payload.owner_id, 'old-owner');
    assert.equal(checkedCurrent, true); assert.deepEqual(fake.opened, []);
  } finally { globalThis.chrome = previous; }
});
test('missing creator host permission is reported without opening dashboard tabs', async () => {
  const fake = stub(); fake.chrome.permissions.contains = async () => false;
  const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any; let failure: any;
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?permissions');
    await syncPerformance(async (_base, path, body: any) => {
      if (path.endsWith('result')) failure = body;
      return Response.json(due);
    }, base, true);
    assert.deepEqual(fake.opened, []); assert.equal(failure.status, 'failed');
    assert.match(failure.error, /creator_host_permission_missing/);
  } finally { globalThis.chrome = previous; }
});
test('same display name with a different account number cannot trigger note collection', async () => {
  const fake = stub(); const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any;
  fake.chrome.tabs.sendMessage = async () => ({ ok: true, dashboard_display_name: '合成作者', dashboard_account_number: 'different', source_url: home });
  const paths: string[] = [];
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?same-name');
    await syncPerformance(async (_base, path) => { paths.push(path); return Response.json(due); }, base, true);
    assert.equal(paths.some(p => p.endsWith('snapshots')), false);
    assert.deepEqual(fake.opened, [home]); assert.deepEqual(fake.removed, [12]);
    assert.match(fake.data.performance_error, /identity_mismatch/);
  } finally { globalThis.chrome = previous; }
});
test('zero accepted rows report failure instead of a successful empty day', async () => {
  const fake = stub(); const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any; let status = '';
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?noaccepted');
    await syncPerformance(async (_base, path, body: any) => {
      if (path.endsWith('performance-sync')) return Response.json(due);
      if (path.endsWith('result')) status = body.status;
      return Response.json({ accepted: 0, complete: false, rejected: [{ error: 'unmatched' }] });
    }, base, true);
    assert.equal(status, 'failed'); assert.equal(fake.data.performance_pending, undefined);
    assert.equal(fake.data.performance_ingest_result.accepted, 0);
  } finally { globalThis.chrome = previous; }
});
test('replaying a previous-day outbox never marks today successful and then checks today', async () => {
  const fake = stub({ performance_pending: { base, payload: { owner_id: 'owner', observed_at: new Date(Date.now() - 2 * 86400000).toISOString(), posts: [] } }, performance_active: { base, owner_id: 'owner', tab_id: 31 } });
  const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any; const paths: string[] = [];
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?midnight');
    await syncPerformance(async (_base, path) => {
      paths.push(path);
      return Response.json(path.endsWith('snapshots') ? { accepted: 1, complete: true } : { ...due, enabled: false });
    }, base, true);
    assert.deepEqual(paths, ['/api/creator/performance-snapshots', '/api/creator/performance-sync']);
    assert.deepEqual(fake.removed, [31]); assert.equal(fake.data.performance_pending, undefined);
  } finally { globalThis.chrome = previous; }
});

test('an interrupted previous account cannot permanently block the current account', async () => {
  const fake = stub({ performance_active: { base, owner_id: 'old-owner', tab_id: 31 } });
  const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any; let checkedCurrent = false;
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?stale-interrupted');
    await syncPerformance(async (_base, path) => {
      if (path.endsWith('result')) throw new Error(path + ': HTTP 422');
      checkedCurrent = true; return Response.json({ ...due, enabled: false });
    }, base, true);
    assert.equal(checkedCurrent, true);
    assert.equal(fake.data.performance_active, undefined);
    assert.equal(fake.data.performance_rejected[0].owner_id, 'old-owner');
  } finally { globalThis.chrome = previous; }
});
test('failure receipts survive a backend outage without starting another capture', async () => {
  const fake = stub(); const previous = globalThis.chrome; globalThis.chrome = fake.chrome as any;
  fake.chrome.tabs.sendMessage = async () => ({ ok: false, error: 'login_required' });
  let offline = true; let failure: any;
  try {
    const { syncPerformance } = await import('../src/performance-sync.ts?failure-outage');
    const request = async (_base: string, path: string, payload?: any) => {
      if (path.endsWith('result')) {
        if (offline) throw new Error('backend offline');
        failure = payload; return Response.json({});
      }
      return Response.json({ ...due, enabled: offline });
    };
    await syncPerformance(request, base, true);
    assert.match(fake.data.performance_active.error, /login_required/);
    offline = false; await syncPerformance(request, base, true);
    assert.equal(fake.data.performance_active, undefined);
    assert.equal(failure.status, 'login_required');
    assert.match(failure.error, /login_required/);
    assert.deepEqual(fake.opened, [home], 'recover the previous receipt before another capture');
  } finally { globalThis.chrome = previous; }
});
