// Menerbitkan dist ke cabang gh-pages (GitHub Pages). Jalankan `npm run terbitkan` di ../ui.
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const sini = dirname(fileURLToPath(import.meta.url)), sementara = mkdtempSync(join(tmpdir(), 'terbit-'));
const env = { ...process.env, GIT_INDEX_FILE: join(sementara, 'index') };      // indeks terpisah, jadi perubahan yang belum di-commit tidak tersentuh
const git = (...a) => execFileSync('git', a, { cwd: sini, env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }).trim();
try {
  const akar = git('rev-parse', '--absolute-git-dir');
  git(`--git-dir=${akar}`, `--work-tree=${join(sini, 'dist')}`, '-C', join(sini, 'dist'), 'add', '-Af', '.');
  const isi = git('write-tree'), lama = git('ls-remote', 'origin', 'refs/heads/gh-pages').split('\t')[0];
  if (lama) git('fetch', '-q', 'origin', 'gh-pages');
  const baru = git('commit-tree', isi, ...(lama ? ['-p', lama] : []), '-m', `Terbitkan ${git('rev-parse', '--short', 'HEAD')}`);
  git('push', '-q', 'origin', `${baru}:refs/heads/gh-pages`);
  console.log(`Terkirim ke gh-pages: ${baru.slice(0, 7)}`);
} finally { rmSync(sementara, { recursive: true, force: true }); }
