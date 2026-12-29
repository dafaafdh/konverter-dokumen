// Menyusun versi publik dari tampilan yang sama. Jalankan setelah `npm run build` di ../ui.
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const sini = dirname(fileURLToPath(import.meta.url)), web = join(sini, '..'), hasil = join(sini, 'dist');
rmSync(hasil, { recursive: true, force: true });
cpSync(join(web, 'ui/dist'), hasil, { recursive: true });
mkdirSync(join(hasil, 'mesin'));
for (const n of ['dokumen.py', 'gaya.py', 'tata_pdf.py', 'dokumen.css', 'acuan.docx', '../pdf_ipynb_to_md.py', 'publik/mesin_publik.py']) cpSync(join(web, n), join(hasil, 'mesin', n.split('/').pop()));
for (const n of ['pekerja.js', 'peramban.js']) cpSync(join(sini, n), join(hasil, n));
writeFileSync(join(hasil, 'gaya.css'), readFileSync(join(web, 'ui/dist/gaya.css'), 'utf8') + readFileSync(join(sini, 'publik.css'), 'utf8'));
writeFileSync(join(hasil, '.nojekyll'), '');

let html = readFileSync(join(web, 'ui/dist/index.html'), 'utf8').replaceAll('\r\n', '\n');
const ganti = (dari, ke) => { if (html.split(dari).length !== 2) throw new Error(`Bagian ini tidak ditemukan tepat sekali di index.html: ${dari}`); html = html.replace(dari, () => ke); };
ganti('<meta name="color-scheme"', `<meta http-equiv="Content-Security-Policy" content="default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'self'">\n<meta name="color-scheme"`);
ganti('Ubah banyak dokumen ke format lain di komputer sendiri.', 'Ubah banyak PDF, Word, Markdown, dan dokumen lain sekaligus. Gratis, dan filenya tidak diunggah ke mana pun.');
ganti('<p class="lokasi">Tersimpan di <button type="button" id="basis" class="tautan" title="Buka folder ini"></button></p>', '<p class="lokasi">Hasil hilang kalau halaman ini ditutup. Unduh dulu yang diperlukan.</p><button type="button" id="basis" class="hanya-lokal"></button>');
ganti('<label class="pilih"><input id="o-ocr" type="checkbox" checked>', '<label class="pilih hanya-lokal"><input id="o-ocr" type="checkbox">');
ganti('<fieldset class="kelompok">\n              <legend>Jika file pernah dikonversi</legend>', '<fieldset class="kelompok hanya-lokal">\n              <legend>Jika file pernah dikonversi</legend>');
ganti('</main>', `</main>
<footer class="kaki"><p>File diproses di browser ini dan tidak dikirim ke server mana pun. Saat pertama kali dipakai, browser mengunduh mesin konversinya (sekitar 25 sampai 60 MB, tergantung formatnya). <a href="https://github.com/dafaafdh/konverter-dokumen">Kode sumber dan versi untuk Windows</a>, yang juga bisa membaca teks di dalam gambar.</p></footer>`);
ganti('<script src="web.js"></script>', '<script src="peramban.js"></script>\n<script src="web.js"></script>');
writeFileSync(join(hasil, 'index.html'), html);
