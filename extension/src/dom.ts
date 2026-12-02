/** The intentionally small, public card DOM adapter. No nickname-based author identities. */
export const NOTE_ANCHOR_SELECTOR = 'a[href*="/explore/"], a[href*="/discovery/item/"], a[href*="/search_result/"]';
export interface NoteMetadata {
  url: string; title: string; author: string; creator_id?: string;
  published_at?: string | number; like_count?: number; collect_count?: number; comment_count?: number;
}
export function extractNoteMetadataFromAnchor(anchor: HTMLAnchorElement, baseUrl: string): NoteMetadata | null {
  let url: URL;
  try { url = new URL(anchor.href, baseUrl); } catch { return null; }
  if (!['www.xiaohongshu.com', 'xiaohongshu.com'].includes(url.hostname)
    || !/^\/(?:explore|discovery\/item|search_result)\/[a-f\d]{24}/i.test(url.pathname)) return null;
  const card = anchor.closest('.note-item, section, [data-note-id]') || anchor;
  const title = card.querySelector('.title, .note-title')?.textContent?.trim() || anchor.title || '';
  if (!title) return null;
  const authorLink = card.querySelector<HTMLAnchorElement>('a[href*="/user/profile/"]');
  let creatorId: string | undefined;
  if (authorLink?.href) {
    const authorUrl = new URL(authorLink.href, baseUrl);
    if (['www.xiaohongshu.com', 'xiaohongshu.com'].includes(authorUrl.hostname)) {
      creatorId = authorUrl.pathname.match(/^\/user\/profile\/([a-zA-Z0-9_-]+)\/?$/)?.[1];
    }
  }
  const result: NoteMetadata = {
    url: url.href, title: title.slice(0, 1000), creator_id: creatorId,
    author: card.querySelector('.author .name, .author-wrapper .name, .nickname')?.textContent?.trim() || '',
  };
  const datetime = card.querySelector('time[datetime]')?.getAttribute('datetime');
  if (datetime) result.published_at = datetime;
  return result;
}
