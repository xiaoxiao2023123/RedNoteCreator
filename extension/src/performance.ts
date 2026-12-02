/** Visible creator-dashboard data only. No cookies, private API calls or inferred watch times. */
export interface Metric { value: number; as_of: string | null; cadence: 'realtime' | 'daily' | 'unknown'; }
export interface PerformancePost {
  note_id?: string; title: string; published_at: string | null;
  content_type: 'image' | 'video' | 'unknown'; visibility: 'public' | 'private' | 'unknown';
  metrics: Record<string, Metric>;
}
export interface VisibleRow { cells: string[]; detail_url?: string; }
const LABELS: Record<string, string[]> = {
  impressions: ['曝光'], views: ['观看', '观看量'], cover_ctr: ['封面点击率'], likes: ['点赞'],
  comments: ['评论'], collects: ['收藏'], follows: ['涨粉'], shares: ['分享'], avg_watch_seconds: ['人均观看时长'],
};
export function shanghaiDate(date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(date);
}
export function offsetDay(day: string, delta: number): string {
  return new Date(Date.parse(day + 'T12:00:00Z') + delta * 86400000).toISOString().slice(0, 10);
}
export function parseValue(raw: string, percent = false): number | null {
  const text = raw.trim().replaceAll(',', '').replaceAll('，', '');
  if (!/^(?:\d+(?:\.\d+)?)(?:%|s|秒)?$/.test(text)) return null;
  const value = Number.parseFloat(text);
  if (!Number.isFinite(value)) return null;
  return percent && text.endsWith('%') ? value / 100 : value;
}
export function publishedTime(raw: string): string | null {
  const match = raw.match(/(20\d{2})[-年/](\d{1,2})[-月/](\d{1,2})日?\s*(\d{1,2})[:时](\d{2})(?:[:分](\d{2}))?/);
  if (!match) return null;
  const [, y, m, d, h, min, sec] = match;
  const value = `${y}-${m!.padStart(2, '0')}-${d!.padStart(2, '0')}T${h!.padStart(2, '0')}:${min}:00+08:00`;
  // The visible table commonly omits seconds. Preserve its minute precision.
  const exact = sec ? value.replace(':00+08', `:${sec}+08`) : value;
  const parsed = new Date(exact);
  if (!Number.isFinite(parsed.getTime())) return null;
  const local = new Date(parsed.getTime() + 8 * 3600000).toISOString().slice(0, 19);
  return local === exact.slice(0, 19) ? exact : null;
}
/** Row identity excludes realtime counters: a metric update is not a page change. */
export function pageIdentity(headers: string[], rows: VisibleRow[]): string {
  const index = headers.findIndex(header => /笔记基础信息|笔记标题/.test(header));
  return JSON.stringify(rows.map(row => {
    try {
      const url = new URL(row.detail_url || '', 'https://creator.xiaohongshu.com');
      const id = url.searchParams.get('noteId');
      if (url.hostname === 'creator.xiaohongshu.com' && id) return id;
    } catch { /* The visible title/date remain the fallback identity. */ }
    return row.cells[index < 0 ? 0 : index] || '';
  }));
}
export function metricValue(key: string, value: number, observedAt: string): Metric {
  if (['views', 'likes'].includes(key)) return { value, as_of: observedAt, cadence: 'realtime' };
  if (['impressions', 'cover_ctr'].includes(key)) return {
    value, as_of: offsetDay(shanghaiDate(new Date(observedAt)), -1) + 'T23:59:59+08:00', cadence: 'daily',
  };
  // The dashboard does not specify the average's denominator or exact cutoff.
  return { value, as_of: null, cadence: key === 'avg_watch_seconds' ? 'daily' : 'unknown' };
}
export function parseRows(headers: string[], rows: VisibleRow[], observedAt: string): PerformancePost[] {
  const normalized = headers.map(h => h.replace(/\s+/g, ''));
  const base = normalized.findIndex(h => /笔记基础信息|笔记标题/.test(h));
  if (base < 0) throw new Error('dashboard_table_headers_changed');
  return rows.flatMap(row => {
    const info = row.cells[base] || '';
    const title = info.split(/发布于|首次发布时间/)[0]!.trim().replace(/^置顶\s*/, '');
    const dateIndex = normalized.indexOf('首次发布时间');
    const published_at = publishedTime(dateIndex >= 0 ? row.cells[dateIndex] || '' : info);
    if (!title || !published_at) return [];
    let note_id: string | undefined;
    try {
      const url = new URL(row.detail_url || '', 'https://creator.xiaohongshu.com');
      const id = url.searchParams.get('noteId');
      if (url.hostname === 'creator.xiaohongshu.com' && id && /^[a-zA-Z0-9_-]{1,100}$/.test(id)) note_id = id;
    } catch { /* Missing identity is resolved conservatively by the backend. */ }
    const metrics: Record<string, Metric> = {};
    for (const [key, labels] of Object.entries(LABELS)) {
      const index = normalized.findIndex(h => labels.includes(h));
      if (index < 0) continue;
      const value = parseValue(row.cells[index] || '', key === 'cover_ctr');
      if (value !== null) metrics[key] = metricValue(key, value, observedAt);
    }
    if (!Object.keys(metrics).length) return [];
    const type = row.cells[normalized.indexOf('体裁')] || '';
    return [{ ...(note_id ? { note_id } : {}), title, published_at,
      content_type: type === '图文' ? 'image' as const : type === '视频' ? 'video' as const : 'unknown' as const,
      visibility: /仅自己可见/.test(info) ? 'private' as const : 'unknown' as const, metrics }];
  });
}
export function dashboardName(text: string): string | null {
  // Read only the navigation header, never an author name from a note row.
  const boundary = text.indexOf('发布笔记');
  if (boundary < 0 || boundary > 2000) return null;
  const lines = text.slice(0, boundary).split('\n').map(s => s.trim()).filter(Boolean);
  const platform = lines.findIndex(s => s === '创作服务平台');
  const candidates = platform >= 0 ? lines.slice(platform + 1).filter(s => s !== '打开创作助手') : [];
  return candidates.length === 1 && candidates[0]!.length <= 200 ? candidates[0]! : null;
}
export function assertIdentity(text: string, expected: string): void {
  const actual = dashboardName(text);
  if (!expected.trim() || !actual || actual !== expected.trim()) throw new Error('dashboard_account_mismatch');
}

/** Resolve only the explicitly displayed account reporting period, never a note's date. */
export function accountPeriod(text: string, now: Date): { period_start: string; period_end: string } | null {
  const match = text.match(/统计周期\s*((?:20\d{2}[-./])?\d{1,2}[-./]\d{1,2})\s*(?:至|~|—)\s*((?:20\d{2}[-./])?\d{1,2}[-./]\d{1,2})/);
  if (!match) return null;
  const today = shanghaiDate(now); const year = Number(today.slice(0, 4));
  const endParts = match[2]!.split(/[-./]/).map(Number);
  const startParts = match[1]!.split(/[-./]/).map(Number);
  const format = (parts: number[], defaultYear: number) => {
    const values = parts.length === 3 ? parts : [defaultYear, ...parts];
    return `${values[0]}-${String(values[1]).padStart(2, '0')}-${String(values[2]).padStart(2, '0')}`;
  };
  let end = format(endParts, year);
  if (endParts.length === 2 && end > today) end = format(endParts, year - 1);
  let start = format(startParts, Number(end.slice(0, 4)));
  if (startParts.length === 2 && start > end) start = format(startParts, Number(end.slice(0, 4)) - 1);
  const days = (Date.parse(end) - Date.parse(start)) / 86400000;
  const age = (Date.parse(today) - Date.parse(end)) / 86400000;
  if (![6, 29].includes(days) || age < 1 || age > 31) return null;
  if (new Date(start).toISOString().slice(0, 10) !== start || new Date(end).toISOString().slice(0, 10) !== end) return null;
  return { period_start: start, period_end: end };
}
export function cardValue(text: string, label: string, signed = false): number | null {
  const relevant = text.split('环比')[0]!.replace(label, '').trim();
  const clean = relevant.replaceAll(',', '').replaceAll('，', '');
  if (!(signed ? /^-?\d+$/ : /^\d+$/).test(clean)) return null;
  return Number(clean);
}
export function accountNumber(text: string): string | null {
  return text.match(/小红书账号\s*[:：]\s*([a-zA-Z0-9_-]{1,100})/)?.[1] || null;
}
export function cardValueFromPage(text: string, label: string, signed = false): number | null {
  const escaped = label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const matches = [...text.matchAll(new RegExp(`(?:^|\\n)\\s*${escaped}\\s*(-?[\\d,]+)\\s*环比`, 'g'))];
  if (matches.length !== 1) return null;
  return cardValue(`${label}\n${matches[0]![1]}\n环比`, label, signed);
}
