import { shanghaiDate } from './performance.ts';
/** Daily capture lives in the extension; Chrome and the local service must be running. */
interface SyncStatus { owner_id?: string; dashboard_display_name?: string; dashboard_account_number?: string; enabled?: boolean; due?: boolean; }
type Request = (base: string, path: string, payload?: unknown) => Promise<Response>;
interface PendingSnapshot { base: string; payload: Record<string, unknown>; }
const RESULT_PATH = '/api/creator/performance-sync-result';
const NOTES_URL = 'https://creator.xiaohongshu.com/statistics/data-analysis';
const HOME_URL = 'https://creator.xiaohongshu.com/new/home';
let pending: Promise<void> | null = null;
let lastCheck = 0;
async function capture(tabId: number, status: SyncStatus, mode: string): Promise<Record<string, any>> {
  for (let i = 0; i < 24; i++) {
    const tab = await chrome.tabs.get(tabId);
    if (tab.status === 'complete' && tab.url?.startsWith(mode === 'account' ? HOME_URL : NOTES_URL)) {
      try {
        return await chrome.tabs.sendMessage(tabId, { type: 'COLLECT_PERFORMANCE', dashboard_display_name: status.dashboard_display_name, dashboard_account_number: status.dashboard_account_number, mode });
      } catch (error) {
        if (!/Receiving end does not exist|Could not establish connection/i.test(String(error))) throw error;
      }
    }
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  throw new Error('dashboard_content_not_ready');
}
function deadline<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('dashboard_capture_timeout')), ms);
    promise.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}
async function deliver(request: Request, item: PendingSnapshot): Promise<boolean> {
  const receipt = await (await request(item.base, '/api/creator/performance-snapshots', item.payload)).json() as { accepted?: number; complete?: boolean; rejected?: unknown[] };
  if (!Number.isInteger(receipt.accepted) || receipt.accepted! < 0) throw new Error('invalid_performance_receipt');
  const observedAt = new Date(String(item.payload.observed_at));
  const currentDay = Number.isFinite(observedAt.getTime()) && shanghaiDate(observedAt) === shanghaiDate();
  await chrome.storage.local.set({ performance_ingest_result: receipt });
  if (receipt.accepted === 0 && currentDay) {
    await request(item.base, RESULT_PATH, { owner_id: item.payload.owner_id, status: 'failed', error: 'no_accepted_snapshots: 作品身份未匹配，请打开自己的作品详情补充ID。' });
  } else if (currentDay) {
    await request(item.base, RESULT_PATH, { owner_id: item.payload.owner_id, status: 'ok' });
  }
  // Replaying yesterday's durable receipt stores historical evidence, never today's success.
  await chrome.storage.local.remove('performance_pending');
  await chrome.storage.local.remove('performance_error');
  return currentDay;
}
async function quarantine(record: object, error: unknown): Promise<void> {
  const saved = await chrome.storage.local.get('performance_rejected');
  const rejected = Array.isArray(saved.performance_rejected) ? saved.performance_rejected : [];
  rejected.push({ ...record, error: String(error), rejected_at: new Date().toISOString() });
  await chrome.storage.local.set({ performance_rejected: rejected.slice(-10) });
}
async function run(request: Request, base: string): Promise<void> {
  const outbox = await chrome.storage.local.get('performance_pending');
  const interrupted = await chrome.storage.local.get('performance_active');
  if (interrupted.performance_active) {
    const previous = interrupted.performance_active as { base: string; owner_id: string; tab_id?: number; error?: string; status?: 'failed' | 'login_required' | 'rate_limited' };
    if (previous.tab_id !== undefined) await chrome.tabs.remove(previous.tab_id).catch(() => {});
    if (!outbox.performance_pending) {
      try {
        await request(previous.base, RESULT_PATH, {
          owner_id: previous.owner_id, status: previous.status || 'failed',
          error: previous.error || 'extension_worker_restarted',
        });
      } catch (error) {
        if (!/HTTP 422/.test(String(error))) throw error;
        await quarantine(previous, error);
      }
    }
    await chrome.storage.local.remove('performance_active');
  }
  if (outbox.performance_pending) {
    try { if (await deliver(request, outbox.performance_pending as PendingSnapshot)) return; }
    catch (error) {
      if (!/HTTP 422/.test(String(error))) throw error;
      // A stale account or invalid payload cannot block the next account forever.
      // Preserve the rejected receipt locally for diagnosis; network failures stay retryable.
      await quarantine(outbox.performance_pending, error);
      await chrome.storage.local.remove('performance_pending');
    }
  }
  const response = await request(base, '/api/creator/performance-sync');
  if (response.status === 204) return;
  const status = await response.json() as SyncStatus;
  if (!status.enabled || !status.due || !status.owner_id || !status.dashboard_display_name || !status.dashboard_account_number) return;
  let tabId: number | undefined; let staged = false; let retainInterrupted = false;
  await chrome.storage.local.set({ performance_active: { base, owner_id: status.owner_id } });
  try {
    if (!await chrome.permissions.contains({ origins: ['https://creator.xiaohongshu.com/*'] })) throw new Error('creator_host_permission_missing: 请重新加载扩展并确认创作者后台访问权限。');
    // Verify the bound account number on home before any note observations.
    const tab = await chrome.tabs.create({ url: HOME_URL, active: false }); tabId = tab.id;
    if (tabId === undefined) throw new Error('dashboard_tab_creation_failed');
    await chrome.storage.local.set({ performance_active: { base, owner_id: status.owner_id, tab_id: tabId } });
    const summary = await deadline(capture(tabId, status, 'account'), 30_000);
    if (!summary?.ok) throw new Error(summary?.error || 'account_identity_check_failed');
    if (summary.dashboard_display_name !== status.dashboard_display_name || summary.dashboard_account_number !== status.dashboard_account_number || summary.source_url !== HOME_URL) throw new Error('dashboard_response_identity_mismatch');
    await chrome.tabs.update(tabId, { url: NOTES_URL });
    const notes = await deadline(capture(tabId, status, 'notes'), 120_000);
    if (!notes?.ok) throw new Error(notes?.error || 'dashboard_capture_failed');
    if (notes.dashboard_display_name !== status.dashboard_display_name || notes.source_url !== NOTES_URL) throw new Error('dashboard_response_identity_mismatch');
    const payload: Record<string, unknown> = {
      owner_id: status.owner_id, dashboard_display_name: status.dashboard_display_name,
      dashboard_account_number: summary.dashboard_account_number || '',
      identity_basis: 'confirmed_display_name', observed_at: notes.observed_at,
      source_url: NOTES_URL, source: 'creator_dashboard', posts: notes.posts, coverage: notes.coverage,
      ...(summary.account ? { account: summary.account } : {}),
    };
    if (summary.account_error && payload.coverage) {
      const coverage = payload.coverage as { errors: string[]; complete: boolean };
      coverage.errors.push(summary.account_error); coverage.complete = false;
    }
    const item = { base, payload };
    await chrome.storage.local.set({ performance_pending: item }); staged = true;
    await deliver(request, item);
  } catch (error) {
    if (!staged) {
      const message = String(error);
      const result = /rate_limited/.test(message) ? 'rate_limited' : /login_required/.test(message) ? 'login_required' : 'failed';
      retainInterrupted = true;
      await chrome.storage.local.set({ performance_active: {
        base, owner_id: status.owner_id, tab_id: tabId, status: result, error: message.slice(0, 500),
      } });
      await request(base, RESULT_PATH, { owner_id: status.owner_id, status: result, error: message.slice(0, 500) });
      retainInterrupted = false;
    }
    throw error;
  } finally {
    if (tabId !== undefined) await chrome.tabs.remove(tabId).catch(() => {});
    if (!retainInterrupted) await chrome.storage.local.remove('performance_active');
  }
}
export function syncPerformance(request: Request, base: string, force = false): Promise<void> {
  if (pending) return pending;
  if (!force && Date.now() - lastCheck < 5 * 60_000) return Promise.resolve();
  lastCheck = Date.now();
  pending = run(request, base).catch(error => chrome.storage.local.set({ performance_error: String(error).slice(0, 500), performance_last_check: Date.now() })).finally(() => { pending = null; });
  return pending;
}
