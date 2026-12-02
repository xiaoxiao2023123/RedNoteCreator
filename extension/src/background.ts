import { syncPerformance } from './performance-sync.ts';
import { COLLECTOR_CAPABILITIES, DEFAULT_BACKEND, normalizeBackend, taskUrl, type BackendHealth, type CollectionTask, type TaskResult } from './protocol.ts';
const ALARM = 'rednote-creator-poll';
const REQUEST_TIMEOUT = 15_000;
const TASK_TIMEOUT = 35_000;
interface ActiveTask { task: CollectionTask; tab_id?: number; backend_url: string; }
interface PendingResult { backend_url: string; result: TaskResult; }
let polling: Promise<void> | null = null;
let active: ActiveTask | null = null;
let lastError = '';
let suspendedUntil = 0;
let nextPollAt = 0;
let lastPollAt = 0;
let waitingReason: 'server_wait' | 'retry' | 'idle' | 'running' = 'idle';
async function backendUrl(): Promise<string> {
  const stored = await chrome.storage.local.get('backend_url');
  return normalizeBackend(stored.backend_url || DEFAULT_BACKEND);
}
async function request(base: string, path: string, payload?: unknown): Promise<Response> {
  const response = await fetch(base + path, {
    method: payload === undefined ? 'GET' : 'POST',
    headers: { 'X-RedNoteCreator': '1', ...(payload === undefined ? {} : { 'Content-Type': 'application/json' }) },
    ...(payload === undefined ? {} : { body: JSON.stringify(payload) }),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT), cache: 'no-store', redirect: 'error',
  });
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response;
}
async function pendingResults(): Promise<PendingResult[]> {
  const state = await chrome.storage.local.get('pending_results');
  return Array.isArray(state.pending_results) ? state.pending_results : [];
}
async function stageResult(base: string, result: TaskResult): Promise<void> {
  const pending = await pendingResults();
  if (!pending.some(item => item.backend_url === base && item.result.task_id === result.task_id)) {
    pending.push({ backend_url: base, result });
    await chrome.storage.local.set({ pending_results: pending });
  }
}
async function flushResults(): Promise<void> {
  const pending = await pendingResults();
  while (pending.length) {
    const item = pending[0]!;
    await request(item.backend_url, '/api/tasks/result', item.result);
    pending.shift();
    await chrome.storage.local.set({ pending_results: pending });
  }
}
async function removeTaskTab(tabId?: number): Promise<void> {
  if (tabId !== undefined) await chrome.tabs.remove(tabId).catch(() => {});
}
async function recover(): Promise<void> {
  const stored = await chrome.storage.local.get('active_task');
  const previous = stored.active_task as ActiveTask | undefined;
  if (previous?.task?.id) {
    await stageResult(previous.backend_url, {
      task_id: previous.task.id, status: 'failed', notes: [], error: 'extension_worker_restarted',
    });
    await removeTaskTab(previous.tab_id);
    await chrome.storage.local.remove('active_task');
  }
}
const ready = recover();
function withDeadline<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('task_timeout')), ms);
    promise.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}
async function executeInTab(tabId: number, task: CollectionTask): Promise<TaskResult> {
  // Retry only a not-yet-installed receiver, not a completed task.
  for (let attempt = 0; attempt < 15; attempt++) {
    const tab = await chrome.tabs.get(tabId);
    if (tab.status === 'complete') {
      try {
        const response = await chrome.tabs.sendMessage(tabId, { type: 'EXECUTE_TASK', task });
        if (!response || response.task_id !== task.id || !['ok', 'empty', 'failed', 'rate_limited'].includes(response.status)) throw new Error('invalid_task_response');
        return response as TaskResult;
      } catch (error) {
        if (!/Receiving end does not exist|Could not establish connection/i.test(String(error))) throw error;
      }
    }
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  throw new Error('content_script_not_ready');
}
async function runTask(base: string, task: CollectionTask): Promise<void> {
  let result: TaskResult;
  active = { task, backend_url: base };
  await chrome.storage.local.set({ active_task: active });
  try {
    const url = new URL(taskUrl(task));
    url.hash = new URLSearchParams({ rednote_creator_task: task.id }).toString();
    const tab = await chrome.tabs.create({ url: url.href, active: false });
    if (tab.id === undefined) throw new Error('task_tab_creation_failed');
    active.tab_id = tab.id;
    await chrome.storage.local.set({ active_task: active });
    result = await withDeadline(executeInTab(tab.id, task), TASK_TIMEOUT);
  } catch (error) {
    result = { task_id: task.id, status: 'failed', notes: [], error: String(error) };
  }
  // Persist before cleanup; the same receipt survives service-worker restart.
  await stageResult(base, result);
  await removeTaskTab(active.tab_id);
  active = null;
  await chrome.storage.local.remove('active_task');
  await flushResults();
}
function scheduleNextPoll(delayMs: number): void {
  nextPollAt = Date.now() + Math.max(1000, delayMs);
  // A persistent one-shot wake follows Retry-After instead of rounding it to
  // the next fixed one-minute tick. Browser sleep may still delay wakeup.
  chrome.alarms.create(ALARM, { when: nextPollAt });
  void chrome.storage.local.set({ next_poll_at: nextPollAt, last_poll_at: lastPollAt });
}
async function poll(): Promise<void> {
  if (polling) return polling;
  let nextDelay = 60_000;
  nextPollAt = 0;
  waitingReason = 'running';
  polling = (async () => {
    await ready;
    lastPollAt = Date.now();
    await flushResults();
    if (active) return;
    if (Date.now() < suspendedUntil) {
      nextDelay = suspendedUntil - Date.now();
      waitingReason = 'server_wait';
      return;
    }
    const base = await backendUrl();
    // Ask once more after finishing a task to learn the server's remaining
    // cooldown immediately. Bound the loop even if a test server has no pacing.
    for (let attempt = 0; attempt < 2; attempt++) {
      // Opt in to new task kinds so older installed extensions never claim them.
      const response = await request(base, `/api/tasks/next?capabilities=${COLLECTOR_CAPABILITIES.join(',')}`);
      if (response.status === 204) {
        const value = Number(response.headers.get('Retry-After') || 60);
        const seconds = Number.isFinite(value) ? Math.max(1, value) : 60;
        suspendedUntil = Date.now() + seconds * 1000;
        nextDelay = seconds * 1000;
        waitingReason = 'server_wait';
        lastError = '';
        return;
      }
      await runTask(base, await response.json() as CollectionTask);
      lastError = '';
    }
    waitingReason = 'idle';
  })().catch((error: unknown) => {
    lastError = String(error);
    waitingReason = 'retry';
  }).finally(() => {
    polling = null;
    scheduleNextPoll(nextDelay);
    void backendUrl().then(base => syncPerformance(request, base))
      .catch((error: unknown) => { lastError = String(error); });
  });
  return polling;
}
function schedule(): void { void poll(); }
chrome.runtime.onInstalled.addListener(schedule);
chrome.runtime.onStartup.addListener(schedule);
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === ALARM) void poll(); });
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const fromExtension = (sender.url || '').startsWith(chrome.runtime.getURL(''));
  let fromXhs = false;
  try { fromXhs = ['www.xiaohongshu.com', 'xiaohongshu.com'].includes(new URL(sender.url || '').hostname); } catch { /* no URL */ }
  if (message?.type === 'CREATOR_OBSERVED' && fromXhs) {
    void backendUrl().then(base => request(base, '/api/creator/ingest', message.data))
      .then(() => { respond({ ok: true }); void poll(); })
      .catch((error: unknown) => { lastError = String(error); respond({ ok: false, error: lastError }); });
    return true;
  }
  if (!fromExtension) return;
  void (async () => {
    await ready;
    if (message.type === 'SET_BACKEND') {
      if (active || (await pendingResults()).length) throw new Error('采集或回执尚未完成，请稍后切换本地服务');
      const base = normalizeBackend(message.backend_url);
      await chrome.storage.local.set({ backend_url: base });
      suspendedUntil = 0;
      respond({ ok: true, backend_url: base });
    } else if (message.type === 'GET_STATUS') {
      const base = await backendUrl(); let connected = false; let error = lastError;
      let health: BackendHealth = {};
      try {
        health = await (await request(base, '/api/health')).json() as BackendHealth;
        connected = true;
      } catch (failure) { error = String(failure); }
      respond({ ok: true, backend_url: base, connected, error,
        extension_version: chrome.runtime.getManifest().version,
        capabilities: [...COLLECTOR_CAPABILITIES], collector: health.collector ?? null,
        active_task: active?.task.id || '', pending_results: (await pendingResults()).length,
        next_poll_at: nextPollAt, last_poll_at: lastPollAt, waiting_reason: waitingReason });
    } else if (message.type === 'SYNC_NOW') {
      void poll(); void syncPerformance(request, await backendUrl(), true); respond({ ok: true });
    } else if (message.type === 'OPEN_WORKSPACE') {
      await chrome.tabs.create({ url: (await backendUrl()) + '/' }); respond({ ok: true });
    } else { respond({ ok: false, error: 'unsupported_message' }); }
  })().catch((error: unknown) => respond({ ok: false, error: String(error) }));
  return true;
});
schedule();
