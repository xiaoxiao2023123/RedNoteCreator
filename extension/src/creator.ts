/** Public creator evidence; never turns the installing user's likes into fan activity. */
import { extractBootstrapStateFromDocument, extractOwnProfileUrlFromDocument } from './page-state.ts';
import { extractNoteMetadataFromAnchor } from './dom.ts';
import { NOTE_ANCHOR_SELECTOR } from './dom.ts';

export interface CreatorProfile {
  creator_id: string; display_name: string; profile_url: string; bio: string; is_self: boolean;
}
export interface CreatorPost {
  note_id: string; creator_id: string; creator_name: string; title: string; body: string; url: string;
  published_at?: string; content_type?: string; like_count?: number; comment_count?: number;
  collect_count?: number; tags?: string[]; detail_read: boolean;
}
export interface CreatorInteraction {
  event_id: string; note_id: string; actor_id: string; kind: 'comment' | 'like' | 'favorite'; text: string;
  actor_name: string; observed_at: string; occurred_at?: string;
}
export interface CreatorObservation {
  profile?: CreatorProfile; posts: CreatorPost[]; interactions: CreatorInteraction[]; source_url: string;
}
const ID = /^[a-zA-Z0-9_-]{1,100}$/;
const NOTE_ID = /^[a-f\d]{24}$/i;
const ORIGIN = 'https://www.xiaohongshu.com';
// Transport limits bound memory and message size; they are not inference thresholds.
const MAX_POSTS = 100;
const MAX_COMMENTS = 100;
function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : {};
}
function str(...values: unknown[]): string {
  return values.find((value): value is string => typeof value === 'string' && !!value.trim())?.trim() || '';
}
function userId(value: unknown): string {
  const user = record(value); const id = str(user.userId, user.user_id, user.id);
  return ID.test(id) ? id : '';
}
export function profileId(url: string): string {
  if (!url) return '';
  try {
    const parsed = new URL(url, ORIGIN);
    if (!['www.xiaohongshu.com', 'xiaohongshu.com'].includes(parsed.hostname)) return '';
    return parsed.pathname.match(/^\/user\/profile\/([a-zA-Z0-9_-]+)\/?$/)?.[1] || '';
  } catch { return ''; }
}
export function noteId(url: string): string {
  try {
    const parsed = new URL(url, ORIGIN);
    if (!['www.xiaohongshu.com', 'xiaohongshu.com'].includes(parsed.hostname)) return '';
    return parsed.pathname.match(/^\/(?:explore|discovery\/item|search_result)\/([a-f\d]{24})\/?$/i)?.[1] || '';
  } catch { return ''; }
}
/** Relative labels stay unknown; observation time is not event time. */
export function absoluteTime(value: unknown): string | undefined {
  let time: number;
  if (typeof value === 'number' || (typeof value === 'string' && /^\d{10,13}$/.test(value))) {
    const numeric = Number(value); time = numeric < 1e12 ? numeric * 1000 : numeric;
  } else if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d\d:\d\d)$/.test(value)) {
    time = Date.parse(value);
  } else { return undefined; }
  return Number.isFinite(time) && time > 0 && time < 8640000000000000
    ? new Date(time).toISOString() : undefined;
}
function count(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value) && value >= 0) return Math.floor(value);
  if (typeof value === 'string' && /^\d+$/.test(value)) return Number(value);
  return undefined;
}
function list(value: unknown): unknown[] {
  if (Array.isArray(value)) return value.flat(2);
  const obj = record(value);
  return Array.isArray(obj.list) ? obj.list : Array.isArray(obj.items) ? obj.items : [];
}
export function parsePost(value: unknown): CreatorPost | null {
  const wrapper = record(value);
  const card = record(wrapper.noteCard || wrapper.note_card || wrapper.note || value);
  const id = str(wrapper.noteId, wrapper.note_id, wrapper.id, card.noteId, card.note_id, card.id);
  const user = record(card.user || card.userInfo || card.user_info);
  const creatorId = userId(user);
  const title = str(card.title, card.displayTitle, card.display_title);
  const body = str(card.desc, card.description, card.body);
  if (!NOTE_ID.test(id) || !creatorId || !(title || body)) return null;
  const metric = record(card.interactInfo || card.interact_info);
  const token = str(wrapper.xsecToken, wrapper.xsec_token, card.xsecToken, card.xsec_token);
  return {
    note_id: id, creator_id: creatorId, creator_name: str(user.nickname, user.nickName, user.nick_name),
    title: title.slice(0, 500), body: body.slice(0, 20000), detail_read: false,
    url: `${ORIGIN}/explore/${id}${token ? `?xsec_token=${encodeURIComponent(token)}` : ''}`,
    published_at: absoluteTime(card.time || card.publishTime || card.publish_time || card.createTime),
    content_type: card.type === 'video' ? 'video' : card.type === 'normal' ? 'image' : undefined,
    like_count: count(metric.likedCount ?? metric.liked_count),
    comment_count: count(metric.commentCount ?? metric.comment_count),
    collect_count: count(metric.collectedCount ?? metric.collected_count),
    tags: list(card.tagList || card.tag_list).map(tag => str(record(tag).name)).filter(Boolean).slice(0, 30),
  };
}
/** A map entry is not proof of a loaded detail: require its note payload and body/video fields. */
export function parseDetailState(detailValue: unknown, expectedId: string, url: string): CreatorPost | null {
  const detail = record(detailValue);
  const note = record(detail.note);
  const declaredId = str(note.noteId, note.note_id, note.id);
  if (!NOTE_ID.test(expectedId) || noteId(url) !== expectedId || (declaredId && declaredId !== expectedId)) return null;
  const creatorId = userId(note.user || note.userInfo || note.user_info);
  const hasBody = ['desc', 'description', 'body'].some(key => typeof note[key] === 'string');
  const hasVideo = note.type === 'video' && Object.keys(record(note.video)).length > 0;
  if (!creatorId || (!hasBody && !hasVideo)) return null;
  const parsed = parsePost({ id: expectedId, note });
  // Captionless videos/images still have a real detail payload. Keep text empty;
  // detail_read means visited, never that a video was transcribed or understood.
  return {
    ...(parsed || {
      note_id: expectedId, creator_id: creatorId,
      creator_name: str(record(note.user || note.userInfo || note.user_info).nickname),
      title: '', body: '', url,
      content_type: note.type === 'video' ? 'video' : note.type === 'normal' ? 'image' : 'unknown',
      published_at: absoluteTime(note.time || note.publishTime || note.publish_time || note.createTime),
    }),
    url, detail_read: true,
  };
}

/** DOM fallback requires a detail container, exact note identity, author and a rendered body/video. */
export function extractDetailDom(doc: Document, url: string): CreatorPost | null {
  const id = noteId(url);
  if (!id) return null;
  const container = doc.querySelector<HTMLElement>('#noteContainer, .note-detail-container');
  if (!container) return null;
  const canonical = doc.querySelector<HTMLLinkElement>('link[rel="canonical"]')?.href || '';
  const declaredId = container.getAttribute('data-note-id') || noteId(canonical);
  if (declaredId !== id) return null;
  const author = container.querySelector<HTMLAnchorElement>('.author-container a[href*="/user/profile/"], .author-wrapper a[href*="/user/profile/"]');
  const creatorId = profileId(author?.href || '');
  const body = container.querySelector('#detail-desc, .note-content .desc');
  const video = container.querySelector('video');
  if (!creatorId || (!body && !video)) return null;
  return {
    note_id: id, creator_id: creatorId, creator_name: author?.textContent?.trim().slice(0, 200) || '',
    title: container.querySelector('#detail-title')?.textContent?.trim().slice(0, 1000) || '',
    body: body?.textContent?.trim().slice(0, 20000) || '', url, detail_read: true,
    content_type: video ? 'video' : 'unknown',
    published_at: absoluteTime(container.querySelector('time[datetime]')?.getAttribute('datetime')),
  };
}

/** Only published profile notes and the current note detail, never saved/liked collections. */
export function extractCreatorState(state: unknown, url: string, ownProfileUrl = '', now = new Date().toISOString()): CreatorObservation {
  const out: CreatorObservation = { posts: [], interactions: [], source_url: url };
  const root = record(state); const user = record(root.user);
  const pageId = profileId(url); const own = record(user.userInfo);
  const confirmedSelf = user.loggedIn === true ? userId(own) : '';
  if (pageId) {
    const page = record(user.userPageData); const basic = record(page.basicInfo || page.basic_info);
    const basicId = userId(basic); const matches = !basicId || basicId === pageId;
    out.profile = {
      creator_id: pageId, display_name: matches ? str(basic.nickname, basic.nickName) : '',
      profile_url: `${ORIGIN}/user/profile/${pageId}`, bio: matches ? str(basic.desc, basic.description) : '',
      is_self: confirmedSelf === pageId || profileId(ownProfileUrl) === pageId,
    };
    for (const item of list(user.notes).slice(0, MAX_POSTS)) {
      const post = parsePost(item);
      if (post?.creator_id === pageId) out.posts.push(post);
    }
  }
  const currentNoteId = noteId(url);
  const detailMap = record(record(root.note).noteDetailMap);
  const detail = record(detailMap[currentNoteId]);
  const post = parseDetailState(detail, currentNoteId, url);
  if (currentNoteId && post) {
    post.url = url; out.posts.push(post);
    for (const item of list(detail.comments).slice(0, MAX_COMMENTS)) {
      const comment = record(item); const actor = record(comment.userInfo || comment.user_info || comment.user);
      const actorId = userId(actor); const id = str(comment.id, comment.commentId, comment.comment_id);
      if (!actorId || !id) continue;
      out.interactions.push({
        event_id: `xhs-comment:${id}`, note_id: currentNoteId, actor_id: actorId, kind: 'comment',
        text: str(comment.content, comment.text).slice(0, 5000), actor_name: str(actor.nickname, actor.nickName),
        observed_at: now, occurred_at: absoluteTime(comment.createTime || comment.create_time || comment.time),
      });
    }
  }
  return out;
}
export interface VisibleNotification {
  text: string; actor_urls: string[]; note_urls: string[]; actor_name?: string;
  notification_id?: string; occurred_at?: string;
}
/** Conservative notification evidence: exact action + one actor + one note in the same item. */
export function parseCreatorNotification(item: VisibleNotification, observedAt: string): CreatorInteraction | null {
  const kind = /赞了你的(?:笔记|作品)/.test(item.text) ? 'like'
    : /收藏了你的(?:笔记|作品)/.test(item.text) ? 'favorite' : null;
  if (!kind || /赞了你的评论|收藏了你的评论/.test(item.text)) return null;
  const actors = [...new Set(item.actor_urls.map(profileId).filter(Boolean))];
  const notes = [...new Set(item.note_urls.map(noteId).filter(Boolean))];
  if (actors.length !== 1 || notes.length !== 1) return null;
  const occurredAt = absoluteTime(item.occurred_at);
  return {
    // Without a native notification id, repeated observations represent one known relation.
    // We deliberately do not invent repeated likes or their occurrence times.
    event_id: `xhs-notification:${item.notification_id || `${kind}:${notes[0]}:${actors[0]}`}`.slice(0, 200),
    note_id: notes[0]!, actor_id: actors[0]!, kind, text: '',
    actor_name: (item.actor_name || '').slice(0, 200), observed_at: observedAt, occurred_at: occurredAt,
  };
}
function collectVisibleNotifications(doc: Document, url: string): CreatorInteraction[] {
  if (!/^\/(?:notification|notifications|message|messages)(?:\/|$)/.test(new URL(url).pathname)) return [];
  const results: CreatorInteraction[] = [];
  const now = new Date().toISOString();
  // Deliberately narrow, experimental adapters. Unsupported DOM produces no invented evidence.
  const items = doc.querySelectorAll<HTMLElement>('.notification-item, .message-item, .interaction-item');
  for (const item of Array.from(items).slice(0, MAX_COMMENTS)) {
    const rect = item.getBoundingClientRect();
    if (!item.getClientRects().length || rect.bottom < 0 || rect.top > (doc.defaultView?.innerHeight || 1000)) continue;
    const actors = Array.from(item.querySelectorAll<HTMLAnchorElement>('a[href*="/user/profile/"]'));
    const notes = Array.from(item.querySelectorAll<HTMLAnchorElement>(NOTE_ANCHOR_SELECTOR));
    const result = parseCreatorNotification({
      text: item.textContent || '', actor_urls: actors.map(anchor => anchor.href),
      note_urls: notes.map(anchor => anchor.href), actor_name: actors[0]?.textContent?.trim(),
      notification_id: item.dataset.notificationId || item.dataset.id,
      occurred_at: item.querySelector('time[datetime]')?.getAttribute('datetime') || undefined,
    }, now);
    if (result) results.push(result);
  }
  return results;
}

export function collectCreatorObservation(doc: Document, url: string): CreatorObservation {
  const state = extractBootstrapStateFromDocument(doc);
  const ownUrl = extractOwnProfileUrlFromDocument(doc, url);
  const out = extractCreatorState(state, url, ownUrl);
  const posts = new Map(out.posts.map(post => [post.note_id, post]));
  const detailDom = extractDetailDom(doc, url);
  if (detailDom && !posts.get(detailDom.note_id)?.detail_read) posts.set(detailDom.note_id, detailDom);
  const currentProfileId = profileId(url);
  if (out.profile) {
    out.profile.display_name ||= doc.querySelector('.user-name, .user-nickname')?.textContent?.trim() || '';
    out.profile.bio ||= doc.querySelector('.user-desc')?.textContent?.trim() || '';
  }
  for (const anchor of Array.from(doc.querySelectorAll<HTMLAnchorElement>(NOTE_ANCHOR_SELECTOR)).slice(0, MAX_POSTS * 2)) {
    const meta = extractNoteMetadataFromAnchor(anchor, url);
    if (!meta) continue;
    const id = noteId(meta.url); if (!id || posts.has(id)) continue;
    const creatorId = meta.creator_id;
    // Current profile URL alone cannot prove authorship: a saved/liked tab may be active.
    if (!creatorId || (currentProfileId && creatorId !== currentProfileId)) continue;
    posts.set(id, {
      note_id: id, creator_id: creatorId, creator_name: meta.author, title: meta.title, body: '', url: meta.url, detail_read: false,
      published_at: absoluteTime(meta.published_at), like_count: meta.like_count,
      collect_count: meta.collect_count, comment_count: meta.comment_count,
    });
  }
  out.posts = [...posts.values()].slice(0, MAX_POSTS);
  out.interactions.push(...collectVisibleNotifications(doc, url));
  return out;
}
/** Ack-based dedupe: failures remain retryable; changed note content enriches the same row. */
export function creatorFingerprint(batch: CreatorObservation): string {
  return JSON.stringify({ ...batch, interactions: batch.interactions.map(({ observed_at, ...item }) => item) });
}
export function installCreatorCollector(win: Window, doc: Document): void {
  let last = ''; let inFlight = false; let dirty = false;
  let timer: number | undefined; let retryDelay = 2000;
  const collect = async (): Promise<void> => {
    if (inFlight) { dirty = true; return; }
    dirty = false;
    const batch = collectCreatorObservation(doc, win.location.href);
    if (!batch.profile && !batch.posts.length && !batch.interactions.length) return;
    const fingerprint = creatorFingerprint(batch); if (fingerprint === last) return;
    inFlight = true;
    try {
      const result = await chrome.runtime.sendMessage({ type: 'CREATOR_OBSERVED', data: batch });
      if (!result?.ok) throw new Error(result?.error || 'creator_ingest_unacknowledged');
      last = fingerprint; retryDelay = 2000;
    } catch (error) {
      console.warn('[RedNoteCreator] Creator collection failed; retrying:', error);
      timer = win.setTimeout(() => { void collect(); }, retryDelay);
      retryDelay = Math.min(retryDelay * 2, 60000);
    } finally {
      inFlight = false;
      // A route/comment update during the request must get one final read.
      // Successful identical snapshots still stop at the fingerprint guard.
      if (dirty) schedule();
    }
  };
  const schedule = (): void => {
    if (timer !== undefined) win.clearTimeout(timer);
    timer = win.setTimeout(() => { void collect(); }, 750);
  };
  doc.addEventListener('scroll', schedule, { passive: true, capture: true });
  win.addEventListener('click', schedule, { passive: true });
  win.addEventListener('popstate', schedule);
  win.addEventListener('message', event => {
    if (event.source === win && event.data?.source === 'rednote-creator-state') schedule();
  });
  doc.addEventListener('visibilitychange', schedule);
  schedule();
}
