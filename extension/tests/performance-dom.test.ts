import test from 'node:test';
import assert from 'node:assert/strict';
import { findPageJumper } from '../src/performance-dom.ts';

function element(text = '', parent: any = null, displayed = true, tag = 'DIV'): any {
  return { innerText: text, parentElement: parent, tagName: tag, getClientRects: () => displayed ? [{}] : [] };
}
function input(parent: any, extra: Record<string, unknown> = {}): any {
  return { ...element('', parent), tagName: 'INPUT', disabled: false, readOnly: false, ...extra };
}
function documentWith(...inputs: any[]): Document {
  return { querySelectorAll: (selector: string) => { assert.equal(selector, 'input'); return inputs; } } as unknown as Document;
}

test('page jumper works when the input itself matches the pagination class selector', () => {
  const outer = element('10 条/页 共53条，6页 1 2 3 4 5 6 跳至 页');
  const jumper = element('跳至\n页', outer);
  const wrapper = element('', jumper);
  const field = input(wrapper, { className: 'd-pagination-jumper-input', closest: () => field });
  const date = input(element('笔记首发时间 2026-06-06 至2026-12-02'));
  assert.equal(findPageJumper(documentWith(date, field)), field);
});
test('jumper lookup accepts the nearest visible region and never inspects broader ancestors', () => {
  const broad = element('whole page');
  Object.defineProperty(broad, 'innerText', { get() { throw new Error('must stop at the smallest matching region'); } });
  const narrow = element('跳至 2 页', broad);
  const field = input(narrow);
  assert.equal(findPageJumper(documentWith(field)), field);
});
test('jumper lookup is bounded to five ancestor levels', () => {
  let parent = element('跳至 页');
  for (let i = 0; i < 4; i++) parent = element('', parent);
  assert.ok(findPageJumper(documentWith(input(parent))), 'fifth ancestor is allowed');
  parent = element('', parent);
  assert.equal(findPageJumper(documentWith(input(parent))), null, 'sixth ancestor is not inspected');
});
test('hidden, disabled, readonly and unrelated fields cannot be selected', () => {
  const region = element('跳至 页');
  assert.equal(findPageJumper(documentWith(
    input(region, { disabled: true }), input(region, { readOnly: true }),
    input(region, { getClientRects: () => [] }), input(element('页码')), input(element('跳至 日期')),
  )), null);
  assert.equal(findPageJumper(documentWith(input(element('跳至 页', null, false)))), null);
  assert.equal(findPageJumper(documentWith(input(element('跳至 页', null, true, 'BODY')))), null);
  assert.equal(findPageJumper(documentWith(input(element('x'.repeat(201) + '跳至 页')))), null);
});

class Node {
  children: Node[] = [];
  parentElement: Node | null = null;
  disabled = false; readOnly = false;
  onClick: (() => void) | null = null;
  attributes: Record<string, string> = {};
  displayed = true;
  tagName: string; innerText: string; className: string;
  constructor(tagName: string, innerText: string, className = '') {
    this.tagName = tagName; this.innerText = innerText; this.className = className;
  }
  get childElementCount() { return this.children.length; }
  append(child: Node) { this.children.push(child); child.parentElement = this; return child; }
  getClientRects() { return this.displayed ? [{}] : []; }
  getAttribute(key: string) { return this.attributes[key] ?? null; }
  hasAttribute(key: string) { return key in this.attributes; }
  closest(selector: string): Node | null {
    for (let node: Node | null = this; node; node = node.parentElement) {
      if (selector.includes('table') && node.tagName === 'TABLE') return node;
      if (selector.includes('select') && ['SELECT', 'OPTION'].includes(node.tagName)) return node;
    }
    return null;
  }
  querySelector(selector: string) { return this.querySelectorAll(selector)[0] || null; }
  querySelectorAll(selector: string): Node[] {
    const all = this.children.flatMap(child => [child, ...child.querySelectorAll('*')]);
    if (selector.includes('table')) return all.filter(n => n.tagName === 'TABLE');
    return all;
  }
  click() { this.onClick?.(); this.parentElement?.click(); }
}
function pagesDoc(regions: Node[], inputs: Node[] = []): Document {
  return { querySelectorAll: (selector: string) => selector === 'input' ? inputs : regions } as unknown as Document;
}

test('numeric fallback activates the smallest exact page-number element and bubbles to its control', async () => {
  const { findPageNumber } = await import('../src/performance-dom.ts');
  const region = new Node('DIV', '共53条，6页 1 2 3 4 5 6 跳至 页', 'd-pagination');
  const button = region.append(new Node('LI', '2', 'd-pagination-item'));
  const label = button.append(new Node('SPAN', '2'));
  let selected = 0; button.onClick = () => { selected = 2; };
  const target = findPageNumber(pagesDoc([region]), 2);
  assert.equal(target, label); target!.click(); assert.equal(selected, 2);
});
test('numeric fallback ignores table numbers, hidden duplicates, disabled ancestors and selected pages', async () => {
  const { findPageNumber } = await import('../src/performance-dom.ts');
  const table = new Node('TABLE', '2'); const tableFake = table.append(new Node('DIV', '2', 'pagination'));
  tableFake.append(new Node('SPAN', '2'));
  const region = new Node('DIV', '1 2 2', 'd-pagination');
  const hidden = region.append(new Node('SPAN', '2')); hidden.displayed = false;
  const disabled = region.append(new Node('BUTTON', '2', 'd-pagination-disabled')); disabled.append(new Node('SPAN', '2'));
  const selected = region.append(new Node('LI', '2')); selected.attributes['aria-current'] = 'page'; selected.append(new Node('SPAN', '2'));
  assert.equal(findPageNumber(pagesDoc([tableFake, region]), 2), null);
  const valid = region.append(new Node('DIV', '2')); valid.attributes.role = 'button';
  assert.equal(findPageNumber(pagesDoc([tableFake, region]), 2), valid);
  assert.equal(findPageNumber(pagesDoc([region]), 3), null);
});
test('numeric fallback rejects a broad container containing the actual note table', async () => {
  const { findPageNumber } = await import('../src/performance-dom.ts');
  const broad = new Node('DIV', '笔记基础信息 2 共53条', 'pagination-layout');
  broad.append(new Node('TABLE', '笔记基础信息')); broad.append(new Node('SPAN', '2'));
  assert.equal(findPageNumber(pagesDoc([broad]), 2), null);
});
test('pagination diagnostics expose bounded control shape without input values or page content', async () => {
  const { paginationDiagnostics } = await import('../src/performance-dom.ts');
  const region = new Node('DIV', '共53条，6页 1 2 跳至 页 https://private.test/?xsec_token=secret-secret-secret 不应包含的稿件正文', 'd-pagination');
  const field = region.append(new Node('INPUT', '', 'd-pagination-input'));
  field.readOnly = true; (field as any).value = 'sensitive-input-value';
  const text = paginationDiagnostics(pagesDoc([region], [field]));
  const result = JSON.parse(text);
  assert.equal(result.inputs[0].readonly, true);
  assert.match(result.regions[0].text, /共53条/);
  assert.doesNotMatch(text, /private|xsec|secret|sensitive|稿件正文/);
  assert.ok(text.length <= 1400);
});

test('next-page lookup is scoped to pagination and respects disabled controls', async () => {
  const { findNextPage } = await import('../src/performance-dom.ts');
  const unrelated = new Node('BUTTON', '下一页');
  const region = new Node('DIV', '1 2 下一页', 'd-pagination');
  const next = region.append(new Node('BUTTON', '下一页', 'd-pagination-next'));
  next.attributes['aria-label'] = '下一页';
  const doc = pagesDoc([region]);
  assert.equal(findNextPage(doc), next);
  next.attributes.disabled = '';
  assert.equal(findNextPage(doc), null);
  assert.notEqual(findNextPage(doc), unrelated);
});
