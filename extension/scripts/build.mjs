import { build } from 'esbuild';
import { mkdir, rm, readFile, access } from 'node:fs/promises';
import { resolve } from 'node:path';
const root = resolve(import.meta.dirname, '..');
await rm(resolve(root, 'dist'), { recursive: true, force: true });
await mkdir(resolve(root, 'dist'), { recursive: true });
await Promise.all(['main', 'content', 'background', 'performance-content'].map(name => build({
  entryPoints: [resolve(root, `src/${name}.ts`)], outfile: resolve(root, `dist/${name}.js`),
  bundle: true, sourcemap: true, target: 'chrome120', format: name === 'background' ? 'esm' : 'iife',
})));
const manifest = JSON.parse(await readFile(resolve(root, 'manifest.json'), 'utf8'));
for (const script of manifest.content_scripts.flatMap(item => item.js).concat(manifest.background.service_worker)) {
  await access(resolve(root, script));
}
console.log('Built standalone RedNoteCreator extension.');
