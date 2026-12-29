import { cpSync, mkdirSync, rmSync } from 'node:fs';
rmSync('dist', { recursive: true, force: true });
mkdirSync('dist');
for (const [dari, ke] of [
  ['src/index.html', 'index.html'], ['src/web.js', 'web.js'], ['src/gaya.css', 'gaya.css'], ['../ikon.png', 'ikon.png'],
  ['node_modules/marked/lib/marked.umd.js', 'marked.js'],
  ['node_modules/dompurify/dist/purify.min.js', 'purify.js'],
  ['node_modules/@fontsource-variable/public-sans/files/public-sans-latin-wght-normal.woff2', 'publicsans.woff2'],
  ['node_modules/@fontsource-variable/public-sans/LICENSE', 'OFL.txt'],
]) cpSync(dari, `dist/${ke}`);
