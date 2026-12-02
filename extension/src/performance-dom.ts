export const isVisible = (element: Element): boolean => element.getClientRects().length > 0;

/** Locate the visible page jumper without relying on framework class names. */
export function findPageJumper(doc: Document): HTMLInputElement | null {
  for (const input of doc.querySelectorAll('input')) {
    if (!isVisible(input) || input.disabled || input.readOnly) continue;
    // Start at the parent: the input itself may also have a pagination class.
    let region = input.parentElement;
    for (let depth = 0; region && depth < 5; depth++, region = region.parentElement) {
      if (region.tagName === 'BODY' || region.tagName === 'HTML') break;
      const text = region.innerText.trim();
      if (isVisible(region) && text.length <= 200 && /跳至\s*\d*\s*页/.test(text)) return input;
    }
  }
  return null;
}

const PAGINATION = '[class*="pagination" i],nav[aria-label*="分页"],[role="navigation"][aria-label*="分页"]';
function paginationRegions(doc: Document): HTMLElement[] {
  return [...doc.querySelectorAll(PAGINATION)].slice(0, 50).filter((element): element is HTMLElement =>
    isVisible(element) && element.tagName !== 'INPUT' && element.tagName !== 'BODY'
    && element.tagName !== 'HTML' && !element.closest('table,[role="table"]')
    && !element.querySelector('table,[role="table"]')
    && typeof (element as HTMLElement).innerText === 'string'
    && (element as HTMLElement).innerText.length <= 600,
  );
}
function unavailable(element: HTMLElement, region: HTMLElement): boolean {
  for (let current: HTMLElement | null = element; current; current = current.parentElement) {
    if (current.hasAttribute('disabled') || current.getAttribute('aria-disabled') === 'true'
      || /(?:^|[\s_-])disabled(?:$|[\s_-])/i.test(current.className)
      || current.getAttribute('aria-current') === 'page') return true;
    if (current === region) break;
  }
  return false;
}
/** Restrict next-page controls to pagination, excluding unrelated tours or forms. */
export function findNextPage(doc: Document): HTMLElement | null {
  for (const region of paginationRegions(doc)) {
    const candidates = [region, ...region.querySelectorAll('button,li,a,[role="button"],[class*="next" i]')];
    for (const element of candidates) {
      if (!isVisible(element) || unavailable(element as HTMLElement, region)) continue;
      const label = (element.getAttribute('aria-label') || element.getAttribute('title')
        || element.textContent || '').trim();
      if (/^(下一页|Next)$/i.test(label)
        || /(?:^|\s)[\w-]*pagination[\w-]*next(?:\s|$)/i.test(String(element.className))) {
        return element as HTMLElement;
      }
    }
  }
  return null;
}
/** Click only a literal page number inside a visible pagination region, never a data cell. */
export function findPageNumber(doc: Document, page: number): HTMLElement | null {
  if (!Number.isInteger(page) || page < 1 || page > 1000) return null;
  for (const region of paginationRegions(doc)) {
    const candidates = [...region.querySelectorAll('button,li,a,[role="button"],span,div')]
      .filter((element): element is HTMLElement => isVisible(element)
        && (element as HTMLElement).innerText.trim() === String(page)
        && !element.closest('table,[role="table"],select,option')
        && !unavailable(element as HTMLElement, region))
      .sort((a, b) => a.childElementCount - b.childElementCount);
    if (candidates.length) return candidates[0]!;
  }
  return null;
}
/** Bounded diagnostics exclude input values, URLs, tokens, note content and the surrounding page. */
export function paginationDiagnostics(doc: Document): string {
  const classes = (element: Element | null) => String(element?.className || '').replace(/[^a-zA-Z0-9_ -]/g, '').slice(0, 100);
  const pageWords = (text: string) => (text.replace(/https?:\/\/\S+/g, '').replace(/[a-zA-Z0-9_-]{16,}/g, '').match(/跳至|前往|上一页|下一页|当前页|每页|页|共\s*\d+\s*条|\b\d{1,4}\b/g) || []).slice(0, 30).join(' ');
  const regions = paginationRegions(doc).slice(0, 3).map(region => ({
    tag: region.tagName, classes: classes(region), text: pageWords(region.innerText),
  }));
  const inputs = [...doc.querySelectorAll('input')].filter(isVisible).slice(0, 6).map(input => ({
    classes: classes(input), parent_classes: classes(input.parentElement), disabled: input.disabled,
    readonly: input.readOnly, context: pageWords(input.parentElement?.innerText || ''),
  }));
  return JSON.stringify({ regions, inputs }).slice(0, 1400);
}
