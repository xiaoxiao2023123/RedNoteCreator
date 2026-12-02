/** MAIN-world read-only bridge: profile/note state and the page's own search responses. */
import { extractXhsSearchResponseNotes, isXhsSearchApiUrl } from './search-response.ts';
const SOURCE = 'rednote-creator-state';
const MAX_BYTES = 2 * 1024 * 1024;
export function safeJsonClone(value: unknown, seen = new WeakSet<object>()): unknown {
  if (!value || typeof value !== 'object') return typeof value === 'function' ? undefined : value;
  if (seen.has(value)) return undefined;
  seen.add(value);
  const obj = value as Record<string, unknown>;
  if (obj.__v_isRef || '_rawValue' in obj) return safeJsonClone(obj._rawValue ?? obj._value, seen);
  if (Array.isArray(value)) return value.slice(0, 300).map(item => safeJsonClone(item, seen));
  const out: Record<string, unknown> = {};
  for (const key of Object.keys(obj)) {
    if (key.startsWith('__v_') || ['dep', 'deps', 'sub', 'subs'].includes(key)) continue;
    try { out[key] = safeJsonClone(obj[key], seen); } catch { /* getters may become stale */ }
  }
  return out;
}
export function buildStateSnapshot(raw: unknown): Record<string, unknown> | null {
  if (!raw || typeof raw !== 'object') return null;
  const state = raw as Record<string, unknown>;
  const user = state.user as Record<string, unknown> | undefined;
  const publicUser: Record<string, unknown> = {};
  // Do not copy saved/liked/history/private messages, even when present in page state.
  for (const key of ['loggedIn', 'userInfo', 'userPageData', 'notes']) {
    if (user && key in user) publicUser[key] = safeJsonClone(user[key]);
  }
  const snapshot: Record<string, unknown> = { user: publicUser };
  if (state.note) snapshot.note = safeJsonClone(state.note);
  return JSON.stringify(snapshot).length <= MAX_BYTES ? snapshot : { user: { loggedIn: publicUser.loggedIn, userInfo: publicUser.userInfo } };
}
if (typeof window !== 'undefined') {
  let last = ''; let timer: number | undefined;
  let searchNotes: unknown[] = [];
  const emit = (force = false): void => {
    const raw = (window as Window & { __INITIAL_STATE__?: unknown }).__INITIAL_STATE__;
    const state = buildStateSnapshot(raw);
    const json = JSON.stringify(state);
    if (force || json !== last) {
      last = json;
      window.postMessage({ source: SOURCE, state, search_notes: searchNotes }, '*');
    }
  };
  const schedule = (): void => {
    if (timer !== undefined) window.clearTimeout(timer);
    timer = window.setTimeout(() => emit(), 750);
  };
  const readResponse = (url: string, payload: unknown): void => {
    if (!isXhsSearchApiUrl(url)) return;
    searchNotes = extractXhsSearchResponseNotes(payload, 100);
    emit(true);
  };
  const originalFetch = window.fetch;
  window.fetch = async function (...args: Parameters<typeof fetch>): Promise<Response> {
    const response = await originalFetch.apply(this, args);
    if (isXhsSearchApiUrl(response.url)) {
      void response.clone().json().then(payload => readResponse(response.url, payload)).catch(() => {});
    }
    return response;
  };
  const originalSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (...args: Parameters<XMLHttpRequest['send']>): void {
    this.addEventListener('load', () => {
      if (!isXhsSearchApiUrl(this.responseURL)) return;
      try { readResponse(this.responseURL, this.responseType === 'json' ? this.response : JSON.parse(this.responseText)); } catch { /* not JSON */ }
    }, { once: true });
    originalSend.apply(this, args);
  };
  window.addEventListener('message', event => {
    if (event.source === window && event.data?.source === 'rednote-creator-request-state') emit(true);
  });
  window.addEventListener('click', schedule, { passive: true });
  window.addEventListener('popstate', schedule);
  document.addEventListener('scroll', schedule, { capture: true, passive: true });
  document.addEventListener('visibilitychange', schedule);
  let attempts = 0;
  const initial = (): void => { emit(); if (++attempts < 30) window.setTimeout(initial, 500); };
  initial();
}
