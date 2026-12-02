import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const source = await readFile(new URL('../popup/popup.js', import.meta.url), 'utf8');
const html = await readFile(new URL('../popup/popup.html', import.meta.url), 'utf8');
const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]!);
const observation = { last_seen_at: '2025-01-01T00:00:00Z', supports_detail: true };

async function render(overrides: Record<string, unknown>) {
  const elements = Object.fromEntries(ids.map(id => [id, {
    textContent: '', dataset: {} as Record<string, string>, hidden: false, value: '',
    addEventListener() {},
  }]));
  const state = { ok: true, connected: true, backend_url: 'http://127.0.0.1:18421',
    extension_version: '0.3.0', capabilities: ['detail'], collector: observation, ...overrides };
  vm.runInNewContext(source, {
    document: { getElementById: (id: string) => elements[id] || null },
    chrome: { runtime: {
      async sendMessage(message: { type: string }) {
        assert.equal(message.type, 'GET_STATUS');
        return state;
      },
      // The popup must never substitute its own manifest for a missing worker version.
      getManifest() { throw new Error('popup must use the responding worker version'); },
    } },
    URL, Date,
  });
  await new Promise(resolve => setImmediate(resolve));
  return elements;
}

test('popup shows worker version and server-observed detail support', async () => {
  const elements = await render({ extension_version: '9.8.7' });
  assert.equal(elements['extension-version']!.textContent, '扩展后台版本：9.8.7');
  assert.match(elements['extension-capabilities']!.textContent, /支持（detail）/);
  assert.match(elements['collector-compatibility']!.textContent, /声明一致/);
  assert.match(elements['collector-compatibility']!.textContent, /不区分同时启用的多个扩展/);
  assert.equal(elements['collector-compatibility']!.dataset.matches, 'true');
});

for (const missing of [
  { extension_version: undefined, capabilities: undefined },
  { extension_version: undefined },
  { capabilities: undefined },
]) {
  test(`popup never claims compatibility when a legacy worker omits ${Object.keys(missing).join('/')}`, async () => {
    const elements = await render(missing);
    assert.match(elements['collector-compatibility']!.textContent, /无法确认正在运行的扩展版本/);
    assert.match(elements['collector-compatibility']!.textContent, /重新加载正确目录/);
    assert.equal(elements['collector-compatibility']!.dataset.matches, 'false');
  });
}

test('popup distinguishes unsupported extension, old server, and not-yet-observed collector', async () => {
  const unsupported = await render({ capabilities: [] });
  assert.match(unsupported['extension-capabilities']!.textContent, /不支持/);
  assert.equal(unsupported['collector-compatibility']!.dataset.matches, 'false');
  for (const collector of [null, undefined, { supports_detail: 'true' }]) {
    const legacy = await render({ collector });
    assert.match(legacy['collector-compatibility']!.textContent, /服务端未提供采集能力诊断/);
    assert.equal(legacy['collector-compatibility']!.dataset.matches, 'false');
  }
  const waiting = await render({ collector: { last_seen_at: null, supports_detail: false } });
  assert.match(waiting['collector-compatibility']!.textContent, /尚未收到采集检查/);
  assert.equal(waiting['collector-compatibility']!.dataset.matches, 'false');
});

test('popup reports a legacy request mismatch and preserves independent background errors', async () => {
  const elements = await render({ collector: { ...observation, supports_detail: false }, error: 'HTTP 500' });
  assert.match(elements['collector-compatibility']!.textContent, /声明不一致/);
  assert.match(elements['collector-compatibility']!.textContent, /仍启用旧扩展/);
  assert.equal(elements['collector-compatibility']!.dataset.matches, 'false');
  assert.match(elements['background-error']!.textContent, /HTTP 500/);
  assert.equal(elements['background-error']!.hidden, false);
});

test('popup does not display a matching capability while the local service is disconnected', async () => {
  const elements = await render({ connected: false });
  assert.match(elements['collector-compatibility']!.textContent, /本机服务未连接/);
  assert.equal(elements['collector-compatibility']!.dataset.matches, 'false');
});
