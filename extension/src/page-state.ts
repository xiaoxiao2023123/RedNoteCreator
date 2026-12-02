/** Isolated-world bridge. Only current public profile/note evidence is consumed. */
let snapshot: unknown = null;
let searchNotes: unknown[] = [];
if (typeof window !== 'undefined') {
  window.addEventListener('message', event => {
    if (event.source !== window || event.data?.source !== 'rednote-creator-state') return;
    if (event.data.state) snapshot = event.data.state;
    if (Array.isArray(event.data.search_notes)) searchNotes = event.data.search_notes.slice(0, 100);
  });
  // document_start bridge may have emitted before document_idle installed us.
  window.postMessage({ source: 'rednote-creator-request-state' }, '*');
}
export function readSearchNotes(): unknown[] { return searchNotes; }
export function extractBootstrapStateFromDocument(doc: Document): unknown {
  return snapshot || (doc.defaultView as (Window & { __INITIAL_STATE__?: unknown }) | null)?.__INITIAL_STATE__ || null;
}
export function extractOwnProfileUrlFromDocument(doc: Document, baseUrl: string): string {
  const exact = ['nav .user a[href*="/user/profile/"]', 'aside .user a[href*="/user/profile/"]', '.main-container .user a[href*="/user/profile/"]'];
  for (const selector of exact) {
    const link = doc.querySelector<HTMLAnchorElement>(selector);
    if (link?.href) return new URL(link.href, baseUrl).href;
  }
  for (const link of Array.from(doc.querySelectorAll<HTMLAnchorElement>('nav a[href*="/user/profile/"], aside a[href*="/user/profile/"]'))) {
    if (link.textContent?.trim() === '我') return new URL(link.href, baseUrl).href;
  }
  return '';
}
