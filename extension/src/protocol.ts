/** Shared transport contracts. The default has no dependency on another product. */
import type { CreatorPost } from './creator.ts';
export const DEFAULT_BACKEND = 'http://127.0.0.1:18421';
export const COLLECTOR_CAPABILITIES = ['detail', 'performance'] as const;
export interface CollectorStatus {
  last_seen_at: string | null;
  supports_detail: boolean;
  supports_performance?: boolean;
}
export interface BackendHealth {
  version?: string;
  collector?: CollectorStatus;
}
export interface CollectionTask {
  id: string; type: 'search' | 'creator' | 'detail'; creator_url?: string; keyword?: string;
  note_id?: string; creator_id?: string; note_url?: string;
  creator_owner_id?: string;
}
export interface TaskResult {
  task_id: string; status: 'ok' | 'empty' | 'failed' | 'rate_limited'; notes: CreatorPost[]; error?: string;
}
export function normalizeBackend(value: unknown): string {
  if (typeof value !== 'string') throw new Error('本地服务地址必须是字符串');
  const url = new URL(value);
  if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.username || url.password
    || url.search || url.hash || url.pathname !== '/') throw new Error('只支持 http://127.0.0.1:端口');
  return url.origin;
}
export function taskUrl(task: CollectionTask): string {
  if (!task.id || task.id.length > 200) throw new Error('invalid_task_id');
  if (task.type === 'search') {
    if (!task.keyword?.trim()) throw new Error('missing_search_keyword');
    const url = new URL('https://www.xiaohongshu.com/search_result');
    url.searchParams.set('keyword', task.keyword.slice(0, 200));
    return url.href;
  }
  if (task.type === 'creator') {
    const url = new URL(task.creator_url || '');
    if (url.protocol !== 'https:' || url.hostname !== 'www.xiaohongshu.com' || url.username
      || url.password || url.port || !/^\/user\/profile\/[a-zA-Z0-9_-]+\/?$/.test(url.pathname)) throw new Error('invalid_creator_url');
    return url.href;
  }
  if (task.type === 'detail') {
    const url = new URL(task.note_url || '');
    const id = url.pathname.match(/^\/(?:explore|discovery\/item|search_result)\/([a-f\d]{24})\/?$/i)?.[1];
    if (url.protocol !== 'https:' || url.hostname !== 'www.xiaohongshu.com' || url.username
      || url.password || url.port || !id || id !== task.note_id
      || !task.creator_id || !/^[a-zA-Z0-9_-]{1,100}$/.test(task.creator_id)) {
      throw new Error('invalid_detail_identity_or_url');
    }
    return url.href;
  }
  throw new Error('unsupported_task_type');
}
export function classifyPageFailure(text: string): 'login_required' | 'rate_limited' | null {
  if (/访问过于频繁|操作频繁|安全验证|滑块验证|异常访问|验证码验证/.test(text)) return 'rate_limited';
  if (/登录后查看|登录后继续|请先登录|扫码登录|手机号登录/.test(text)) return 'login_required';
  return null;
}
