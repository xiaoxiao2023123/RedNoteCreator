import { findPageJumper, findPageNumber, paginationDiagnostics } from './performance-dom.ts';
import { accountNumber, accountPeriod, assertIdentity, cardValue, cardValueFromPage, offsetDay, parseRows, shanghaiDate, type PerformancePost, type Metric } from './performance.ts';
import { classifyPageFailure } from './protocol.ts';
const delay = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));
const visible = (element: Element): boolean => !!(element as HTMLElement).getClientRects().length;
function tableRows(): { headers: string[]; rows: { cells: string[]; detail_url?: string }[]; expected: number | null } {
  const tables = [...document.querySelectorAll('table')].filter(visible);
  const table = tables.find(t => /笔记基础信息|笔记标题/.test(t.innerText));
  if (!table) throw new Error('dashboard_table_not_ready');
  const headers = [...table.querySelectorAll('thead th')].map(c => c.textContent?.trim() || '');
  const rows = [...table.querySelectorAll('tbody tr')].filter(visible).map(tr => ({
    cells: [...tr.querySelectorAll('td')].map(c => (c as HTMLElement).innerText.trim()),
    detail_url: [...tr.querySelectorAll('a[href]')].find(a => a.textContent?.includes('分析详情'))?.getAttribute('href') || undefined,
  }));
  const total = document.body.innerText.match(/共\s*(\d+)\s*条/);
  return { headers, rows, expected: total ? Number(total[1]) : null };
}
function guard(name: string): void {
  const failure = classifyPageFailure(document.body.innerText);
  if (failure) throw new Error(failure);
  assertIdentity(document.body.innerText, name);
}
async function settle(previous?: string): Promise<ReturnType<typeof tableRows>> {
  let last = ''; let stable = 0;
  for (let i = 0; i < 40; i++) {
    await delay(250);
    const failure = classifyPageFailure(document.body.innerText);
    if (failure) throw new Error(failure);
    try {
      const table = tableRows(); const key = JSON.stringify(table);
      if (key === last && key !== previous && !/加载中/.test(document.body.innerText)) stable++;
      else stable = 0;
      if (stable >= 2) return table;
      last = key;
    } catch { /* wait for the ordinary page table */ }
  }
  throw new Error('dashboard_table_timeout');
}
function dateInputs(): HTMLInputElement[] {
  return [...document.querySelectorAll('input')].filter(input => visible(input) && /^20\d{2}-\d{2}-\d{2}$/.test(input.value));
}
async function dateRange(): Promise<void> {
  const inputs = dateInputs();
  if (inputs.length !== 2) throw new Error('dashboard_date_filter_unavailable');
  const values = [offsetDay(shanghaiDate(), -179), shanghaiDate()];
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
  for (let i = 0; i < 2; i++) {
    const input = inputs[i]!;
    if (input.disabled || input.readOnly) throw new Error('dashboard_date_filter_readonly');
    input.focus(); setter.call(input, values[i]);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); input.blur();
    await delay(300);
  }
  await settle();
  if (dateInputs().some((input, i) => input.value !== values[i])) throw new Error('dashboard_date_filter_not_applied');
}
function nextPage(): HTMLElement | null {
  const candidates = [...document.querySelectorAll('button,li,a,[role="button"],[class*="pagination"]')];
  const next = candidates.find(el => visible(el) && (
    /^(下一页|Next)$/.test((el.getAttribute('aria-label') || el.getAttribute('title') || el.textContent || '').trim())
    || /(?:^|\s)[\w-]*pagination[\w-]*next(?:\s|$)/i.test(el.className)
  ));
  if (!next || next.getAttribute('aria-disabled') === 'true' || next.hasAttribute('disabled') || /disabled/.test(next.className)) return null;
  return next as HTMLElement;
}
function advancePage(page: number): boolean {
  const next = nextPage();
  if (next) { next.click(); return true; }
  const numbered = findPageNumber(document, page);
  if (numbered) { numbered.click(); return true; }
  // Some dashboard versions expose only arrow icons plus the visible "跳至…页" input.
  const input = findPageJumper(document);
  if (!input) return false;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
  input.focus(); setter.call(input, String(page));
  input.dispatchEvent(new Event('input', { bubbles: true }));
  input.dispatchEvent(new Event('change', { bubbles: true }));
  input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true }));
  input.blur(); return true;
}
async function notes(name: string): Promise<Record<string, unknown>> {
  await settle(); guard(name);
  const errors: string[] = [];
  try { await dateRange(); } catch (error) { errors.push(String(error)); }
  guard(name);
  const result = new Map<string, PerformancePost>(); let pages = 0; let expected: number | null = null; let complete = false;
  let state = await settle(); const signatures = new Set<string>();
  for (; pages < 20;) {
    guard(name);
    const signature = JSON.stringify(state);
    if (signatures.has(signature)) { errors.push('pagination_repeated_page'); break; }
    signatures.add(signature); pages++;
    const captured = parseRows(state.headers, state.rows, new Date().toISOString());
    if (captured.length !== state.rows.length) errors.push('some_rows_missing_title_date_or_metrics');
    for (const post of captured) result.set(post.note_id || `${post.title}|${post.published_at}`, post);
    expected = state.expected;
    if (expected !== null && result.size >= expected) { complete = errors.length === 0; break; }
    if (!advancePage(pages + 1)) { errors.push('next_page_unavailable: ' + paginationDiagnostics(document)); break; }
    try { state = await settle(signature); } catch (error) { errors.push(String(error) + ': ' + paginationDiagnostics(document)); break; }
  }
  if (pages >= 20 && !complete) errors.push('page_limit_reached');
  guard(name);
  return { posts: [...result.values()], coverage: { complete, pages, expected_posts: expected, collected_posts: result.size, errors } };
}
function accountMetric(label: string, signed = false): number | null {
  const el = [...document.querySelectorAll('span,div,p')].find(e => visible(e) && e.children.length === 0 && e.textContent?.trim() === label);
  let parent = el?.parentElement;
  for (let depth = 0; parent && depth < 3; depth++, parent = parent.parentElement) {
    const value = cardValue(parent.innerText, label, signed);
    if (value !== null) return value;
  }
  return cardValueFromPage(document.body.innerText, label, signed);
}
function account(name: string): Record<string, unknown> {
  guard(name); const now = new Date();
  const period = accountPeriod(document.body.innerText, now);
  if (!period) return { account: null, account_error: 'account_period_dates_unavailable' };
  const labels: Record<string, string[]> = { views: ['观看数', '观看'], impressions: ['曝光数', '曝光'], profile_visits: ['主页访客', '主页访客数'], new_followers: ['新增粉丝', '新增关注'], unfollows: ['掉粉数', '取消关注'], net_followers: ['净涨粉', '净增粉丝', '净增关注'] };
  const metrics: Record<string, Metric> = {};
  for (const [key, aliases] of Object.entries(labels)) {
    const value = aliases.map(label => accountMetric(label, key === 'net_followers')).find(n => n !== null);
    if (value !== undefined && value !== null) metrics[key] = { value, as_of: period.period_end + 'T23:59:59+08:00', cadence: 'daily' };
  }
  const missing = Object.keys(labels).filter(key => !(key in metrics));
  return Object.keys(metrics).length ? {
    account: { ...period, metrics, source_url: location.href.split(/[?#]/)[0] },
    ...(missing.length ? { account_error: 'account_metrics_missing: ' + missing.join(',') } : {}),
  } : { account: null, account_error: 'account_cards_unavailable' };
}
let collecting = false;
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.id !== chrome.runtime.id || message?.type !== 'COLLECT_PERFORMANCE') return;
  if (collecting) { respond({ ok: false, error: 'dashboard_capture_busy' }); return; }
  collecting = true;
  void (async () => {
    const name = String(message.dashboard_display_name || '');
    if (location.hostname !== 'creator.xiaohongshu.com') throw new Error('invalid_dashboard_origin');
    let number: string | null = null;
    if (message.mode === 'account') {
      for (let i = 0; i < 20 && !accountNumber(document.body.innerText); i++) {
        const failure = classifyPageFailure(document.body.innerText);
        if (failure) throw new Error(failure);
        await delay(250);
      }
      guard(name); number = accountNumber(document.body.innerText);
      if (!message.dashboard_account_number || number !== message.dashboard_account_number) throw new Error('dashboard_account_number_mismatch');
    }
    const data = message.mode === 'account' ? account(name) : await notes(name);
    respond({ ok: true, ...data, dashboard_account_number: number, dashboard_display_name: name, source_url: location.href.split(/[?#]/)[0], observed_at: new Date().toISOString() });
  })().catch(error => respond({ ok: false, error: String(error) })).finally(() => { collecting = false; });
  return true;
});
