'use strict';
const $ = (id) => document.getElementById(id);
const tampil = (el, ya) => el.classList.toggle('hidden', !ya);
const buat = (tag, kelas, ...isi) => { const e = document.createElement(tag); if (kelas) e.className = kelas; e.append(...isi); return e; };
const angka = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 1 });
const ukuran = (b) => b < 1e6 ? `${angka.format(Math.max(1, Math.round(b / 1e3)))} KB` : `${angka.format(b / 1e6)} MB`;
const tanggal = (t) => t ? new Date(t).toLocaleString('id-ID', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
const tulis = (el, teks) => { if (el.textContent !== teks) el.textContent = teks; };
const JUDUL = document.title;

// ---- format ----
// Server menentukan format yang sanggup dikerjakan lewat /api/keadaan: "masuk" (ekstensi yang diterima) dan
// "keluar" (format tujuan). Selama belum dikirim, nilainya seperti sekarang. Yang dipilih dikirim ke /api/mulai sebagai "ke".
const FORMAT = { md: 'Markdown', html: 'HTML', txt: 'Teks polos', docx: 'Word', pdf: 'PDF', odt: 'ODT', epub: 'EPUB', rtf: 'RTF' };
const namaFormat = (f) => FORMAT[f] || f.toUpperCase();
let masuk = ['pdf', 'ipynb'], keluar = [], ke = 'md';
const sebut = (a, kata) => a.length < 2 ? a.join('') : `${a.slice(0, -1).join(', ')} ${kata} ${a.at(-1)}`;
const sebutMasuk = (kata, kecuali) => sebut(masuk.filter((x) => x !== kecuali).map((x) => x.toUpperCase()), kata);

function pakaiFormat(k) {
  if (k.masuk?.length) masuk = k.masuk;
  $('i-file').accept = masuk.map((x) => `.${x}`).join();
  const baru = k.keluar?.length ? k.keluar : ['md'];
  if (baru.join() === keluar.join()) return;
  keluar = baru;
  if (!keluar.includes(ke)) ke = keluar[0];
  $('tujuan-isi').replaceChildren(...keluar.map((f) => {
    const r = buat('input', '');
    r.type = 'radio'; r.name = 'ke'; r.value = f; r.checked = f === ke;
    r.onchange = () => { ke = f; try { localStorage.ke = f; } catch { /* tetap jalan tanpa disimpan */ } gambarTaruh(); gambarKerja(); };
    return buat('label', 'ubin', r, buat('span', '', ikonFile(f, 34), buat('span', '', namaFormat(f))));
  }));
  gambarTaruh();
  if (riwayat.length) gambarRiwayat();                      // label format di daftar ikut menyesuaikan
}

// Gambar di area menaruh file: jenis yang diterima, lalu format tujuannya.
function gambarTaruh() {
  const asal = masuk.filter((x) => x !== ke).slice(0, 3), tengah = (asal.length - 1) / 2;
  const kipas = buat('div', 'kipas', ...asal.map((x, n) => { const s = ikonFile(x, 72); s.style.transform = `rotate(${(n - tengah) * 9}deg) translateY(${Math.abs(n - tengah) * 6}px)`; return s; }));
  const panah = ikon('kanan'); panah.setAttribute('class', 'panah-kanan'); panah.setAttribute('width', 32); panah.setAttribute('height', 32);
  for (const [k, v] of [['fill', 'none'], ['stroke', 'currentColor'], ['stroke-width', 2]]) panah.setAttribute(k, v);
  $('taruh-gambar').replaceChildren(kipas, panah, ikonFile(ke, 84));
}

// ---- server ----
// Di versi publik tidak ada server: publik/peramban.js menjawab permintaan yang sama di dalam browser.
const LOKAL = !window.mesinPeramban, KE_SERVER = LOKAL ? (...a) => fetch(...a) : window.mesinPeramban.minta;
class Putus extends Error {}
const urusi = (e) => { if (!(e instanceof Putus)) kabar(e.message); };

async function minta(jalur, isi, opsi = {}) {
  let r;
  try {
    r = await KE_SERVER(jalur, isi === undefined ? opsi : { method: 'POST', headers: { 'X-Aplikasi': 'pdf-ipynb-to-md' }, body: isi instanceof Blob ? isi : JSON.stringify(isi), ...opsi });
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    terputus();
    throw new Putus();
  }
  if (r.ok) return r;
  throw new Error((await r.json().catch(() => ({}))).pesan || 'Tidak berhasil. Coba lagi.');
}
const ambil = async (...a) => (await minta(...a)).json();

let menyambung;
function terputus() {
  tampil($('putus'), true);
  clearTimeout(menyambung);
  menyambung = setTimeout(async () => {
    try { await fetch('/api/keadaan'); } catch { return terputus(); }
    tampil($('putus'), false);
    const tadi = keadaan.items.length;
    dikenal.clear(); tadiJalan = false;
    await segarkan(); muatRiwayat();
    if (tadi && !keadaan.items.length) kabar('Antrean kosong karena server dimulai ulang. Tambahkan lagi file yang belum selesai.');
  }, 2000);
}

let timerKabar;
function kabar(teks, urungkan) {
  $('kabar-teks').textContent = teks;
  tampil($('kabar-tombol'), !!urungkan);
  $('kabar-tombol').onclick = () => { tutupKabar(); urungkan?.(); };
  $('kabar').classList.add('tampak');
  clearTimeout(timerKabar);
  timerKabar = setTimeout(tutupKabar, JEDA_KABAR);
}
const JEDA_KABAR = 6000;
const tutupKabar = () => { clearTimeout(timerKabar); $('kabar').classList.remove('tampak'); };

async function unduh(tombol, isi) {
  const label = tombol.textContent;
  tombol.disabled = true; tombol.textContent = 'Menyiapkan';
  try {
    const r = await minta('/api/unduh', isi);
    const a = buat('a'), url = URL.createObjectURL(await r.blob());
    a.href = url; a.download = decodeURIComponent(r.headers.get('Content-Disposition').split("''")[1]);
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) { urusi(e); } finally { tombol.disabled = false; tombol.textContent = label; }
}

// ---- gerak dan gambar ----
const tenang = matchMedia('(prefers-reduced-motion: reduce)');
const gerak = (el, dari, opsi) => tenang.matches ? null : el.animate([dari, {}], { duration: 220, easing: 'cubic-bezier(0.22, 1, 0.36, 1)', fill: 'backwards', ...opsi });

const BENTUK = { kanan: 'M4 12h15M13 6l6 6-6 6', panah: 'M6 9l6 6 6-6', silang: 'M6 6l12 12M18 6L6 18' };
function ikon(nama) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), p = document.createElementNS(NS, 'path');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('class', nama === 'panah' ? 'ikon panah' : 'ikon'); svg.setAttribute('aria-hidden', 'true');
  p.setAttribute('d', BENTUK[nama]);
  svg.append(p);
  return svg;
}

// Ikon file: lembar berlipat dengan nama jenisnya. Satu warna untuk tiap jenis.
const WARNA = { pdf: '#C2362B', ipynb: '#B85A08', docx: '#2B5FB8', md: '#2A3342', html: '#0F766E', txt: '#5B6675', odt: '#2B7A4B', epub: '#7A5A12', rtf: '#5B6675' };
function ikonFile(jenis, tinggi) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), warna = WARNA[jenis] || '#5B6675';
  const unsur = (tag, a) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); svg.append(e); return e; };
  for (const [k, v] of [['viewBox', '0 0 40 48'], ['height', tinggi], ['width', tinggi * 40 / 48], ['aria-hidden', 'true']]) svg.setAttribute(k, v);
  unsur('path', { d: 'M4 1h23l12 12v30a4 4 0 0 1-4 4H5a4 4 0 0 1-4-4V4a3 3 0 0 1 3-3z', fill: '#FFFFFF', stroke: '#B7C0CD', 'stroke-width': 1.5 });
  unsur('path', { d: 'M27 1l12 12H29a2 2 0 0 1-2-2z', fill: '#DDE3EC', stroke: '#B7C0CD', 'stroke-width': 1.5, 'stroke-linejoin': 'round' });
  unsur('path', { d: 'M7 12h13M7 18h20', stroke: '#CBD2DD', 'stroke-width': 2.5, 'stroke-linecap': 'round' });
  unsur('path', { d: 'M1 26h38v14H1z', fill: warna });
  unsur('text', { x: 20, y: 36.6, fill: '#FFFFFF', 'font-size': jenis.length > 4 ? 9 : 10.5, 'font-weight': 700, 'text-anchor': 'middle' }).textContent = jenis.toUpperCase();
  return svg;
}
const ekstensi = (nama) => nama.split('.').pop().toLowerCase();

// ---- menambah file ----
const cocokMasuk = (n) => masuk.includes(ekstensi(n)), ABAIKAN = /(^|\/)[.~]/;     // .ipynb_checkpoints, ~$sementara
const urutan = new Intl.Collator('id', { numeric: true });
const dikenal = new Map();                                   // kunci file -> id di antrean
let keadaan = { items: [] }, unggahan = null;

async function telusuri(entri, induk, hasil) {
  const jalur = induk + entri.name;
  if (ABAIKAN.test(jalur)) return;
  if (entri.isFile) { hasil.push({ jalur, file: await new Promise((ya, tidak) => entri.file(ya, tidak)) }); return; }
  const pembaca = entri.createReader();
  for (;;) {                                                 // readEntries memberi paling banyak 100 per panggilan
    const isi = await new Promise((ya, tidak) => pembaca.readEntries(ya, tidak));
    if (!isi.length) return;
    for (const e of isi) await telusuri(e, `${jalur}/`, hasil);
  }
}

async function tambah(calon) {
  await tuntaskan();
  const bersih = calon.filter((c) => !ABAIKAN.test(c.jalur));
  const cocok = bersih.filter((c) => cocokMasuk(c.jalur));
  const lain = bersih.length - cocok.length;
  const menunggu = new Set(keadaan.items.filter((i) => i.status === 'menunggu' || i.status === 'jalan').map((i) => i.id));
  const kunci = (c) => `${c.jalur}|${c.file.size}|${c.file.lastModified}`;
  const baru = cocok.filter((c) => !dikenal.has(kunci(c)) || !(dikenal.get(kunci(c)) === 0 || menunggu.has(dikenal.get(kunci(c)))));
  const dilewati = lain ? ` ${lain} file lain dilewati karena bukan ${sebutMasuk('atau')}.` : '';
  if (!baru.length) {
    kabar(cocok.length ? 'File itu sudah ada di antrean.' : `Tidak ada ${sebutMasuk('atau')} di sana.${dilewati}`);
    return;
  }
  baru.sort((a, b) => urutan.compare(a.jalur, b.jalur));
  location.hash = '#kerja';
  for (const c of baru) dikenal.set(kunci(c), 0);
  if (!unggahan) unggahan = { antre: [], total: 0, selesai: 0, gagal: [], batal: new AbortController() };
  const u = unggahan, pertama = !u.total;
  u.antre.push(...baru); u.total += baru.length; u.lain = (u.lain || 0) + lain;
  gambarUnggahan();
  if (!pertama) return;
  for (let c; (c = u.antre.shift());) {                      // satu per satu supaya urutannya tetap
    u.kini = c.jalur; gambarUnggahan();
    try {
      const { id } = await ambil(`/api/unggah?jalur=${encodeURIComponent(c.jalur)}`, c.file, { signal: u.batal.signal });
      dikenal.set(kunci(c), id);
    } catch (e) {
      dikenal.delete(kunci(c));
      if (e.name === 'AbortError' || e instanceof Putus) { for (const s of u.antre.splice(0)) dikenal.delete(kunci(s)); break; }
      u.gagal.push(c.file.name);
    }
    u.selesai++; gambarUnggahan();
  }
  unggahan = null; gambarUnggahan();
  await segarkan();
  if (u.gagal.length) kabar(`${u.gagal.length} file tidak bisa ditambahkan: ${u.gagal.slice(0, 3).join(', ')}${u.gagal.length > 3 ? ', dan lainnya' : ''}.`);
  else if (u.lain && !u.batal.signal.aborted) kabar(`${u.selesai} file ditambahkan. ${u.lain} file lain dilewati karena bukan ${sebutMasuk('atau')}.`);
}

let terakhirSegar = 0;
function gambarUnggahan() {
  const u = unggahan;
  tampil($('unggah'), !!u);
  if (!u) return;
  $('unggah-teks').textContent = `Menambahkan ${Math.min(u.selesai + 1, u.total)} dari ${u.total} file${u.kini ? `: ${u.kini.split('/').pop()}` : ''}`;
  $('unggah-bar').max = u.total; $('unggah-bar').value = u.selesai;
  if (Date.now() - terakhirSegar > 700) segarkan();
}

// ---- antrean ----
const baris = new Map(), kelompok = new Map(), tertutup = new Set();
const akar = (i) => i.folder.split('/')[0];
const beres = (i) => i.status === 'selesai' || i.status === 'sama';
const kirim = async (jalur, isi) => { try { gambarAntrean(await ambil(jalur, isi)); segarkan(); } catch (e) { urusi(e); } };
const pilihan = () => ({ ke, gambar: $('o-gambar').checked, ocr: $('o-ocr').checked, baru: document.querySelector('[name=lama]:checked').value === 'baru' });
const jumlah = (...n) => n.filter(Boolean).join(', ');

// Menghapus bisa diurungkan: barisnya langsung hilang, tetapi server baru diberi tahu setelah kabarnya lewat.
// Saat konversi berjalan server bisa saja sedang mengambil file itu, jadi langsung dihapus.
const buangan = new Set();
let timerBuang;
function keluarkan(ids, teks) {
  if (keadaan.jalan) return kirim('/api/hapus', { ids });
  tuntaskan();
  for (const id of ids) buangan.add(id);
  gambarAntrean(terakhir);
  kabar(teks, () => { clearTimeout(timerBuang); buangan.clear(); gambarAntrean(terakhir); });
  timerBuang = setTimeout(tuntaskan, JEDA_KABAR + 300);
}
async function tuntaskan(opsi = {}) {
  clearTimeout(timerBuang);
  if (!buangan.size) return;
  const ids = [...buangan];
  tampil($('kabar-tombol'), false);
  try {
    const k = await ambil('/api/hapus', { ids }, opsi);
    for (const id of ids) buangan.delete(id);
    gambarAntrean(k);
  } catch (e) { for (const id of ids) buangan.delete(id); urusi(e); }
}

function tombolSilang(label, fn) {
  const t = buat('button', 'ikon-t', ikon('silang'));
  t.type = 'button'; t.setAttribute('aria-label', label); t.title = label; t.onclick = fn;
  return t;
}

function buatBaris(i) {
  const sub = i.folder.split('/').slice(1).join('/');
  const nama = buat('a', 'nama', buat('span', '', i.nama), ...(sub ? [buat('small', '', sub)] : []));
  const status = buat('span', 'status'), pesan = buat('small', 'pesan hidden'), ulang = buat('button', 'tautan hidden', 'Ulangi');
  nama.append(pesan);
  ulang.type = 'button'; ulang.setAttribute('aria-label', `Ulangi ${i.nama}`); ulang.onclick = () => kirim('/api/mulai', { ...pilihan(), ulangi: [i.id] });
  const buang = tombolSilang(`Keluarkan ${i.nama} dari antrean`, () => keluarkan([i.id], `${i.nama} dikeluarkan dari antrean.`));
  return { li: buat('li', 'berkas', ikonFile(ekstensi(i.nama), 40), nama, status, ulang, buang), nama, status, pesan, ulang, buang, sidik: '' };
}

function isiBaris(b, i) {
  const sidik = `${i.status}${i.selesai}/${i.total}`;
  if (sidik === b.sidik) return;
  b.sidik = sidik;
  if (beres(i)) b.nama.href = `#hasil/${i.hash}`; else b.nama.removeAttribute('href');
  b.status.textContent = { menunggu: ukuran(i.ukuran), jalan: i.selesai ? `${i.selesai} dari ${i.total} ${i.satuan}` : 'Membaca file', selesai: 'Selesai', sama: 'Sama dengan file lain', gagal: 'Gagal' }[i.status];
  tulis(b.pesan, i.pesan); tampil(b.pesan, i.status === 'gagal'); tampil(b.ulang, i.status === 'gagal');
  b.li.className = `berkas ${{ jalan: 'jalan', selesai: 'beres', sama: 'beres', gagal: 'gagal-b' }[i.status] || ''}`;
  b.li.style.setProperty('--maju', i.status === 'jalan' && i.total ? i.selesai / i.total : 0);
  b.buang.disabled = i.status === 'jalan';
}

function buatKelompok(nama) {
  const ul = buat('ul', '');
  if (!nama) { const judul = buat('div', 'folder-kepala', buat('h2', '', 'File tanpa folder')); return { el: buat('section', 'kartu', judul, ul), ul, judul }; }
  const hitung = buat('small', ''), buka = buat('button', '', ikon('panah'), buat('span', '', nama));
  buka.type = 'button';
  const zip = buat('button', 'tautan hidden', 'Unduh ZIP');
  zip.type = 'button'; zip.setAttribute('aria-label', `Unduh ZIP folder ${nama}`);
  const g = { ul, hitung, buka, zip };
  g.hapus = tombolSilang(`Keluarkan folder ${nama} dari antrean`, () => keluarkan(g.items.map((i) => i.id), `Folder ${nama} dikeluarkan dari antrean.`));
  g.el = buat('section', 'kartu', buat('div', 'folder-kepala', buat('h2', '', buka), hitung, zip, g.hapus), ul);
  g.el.setAttribute('aria-label', `Folder ${nama}`);
  buka.onclick = () => { if (!tertutup.delete(nama)) tertutup.add(nama); gambarKelompok(g, nama); };
  zip.onclick = () => unduh(zip, { ids: g.items.filter(beres).map((i) => i.id) });
  return g;
}

function gambarKelompok(g, nama) {
  if (!nama) return tampil(g.judul, keadaan.items.some((i) => i.folder));
  const selesai = g.items.filter(beres).length, gagal = g.items.filter((i) => i.status === 'gagal').length;
  tulis(g.hitung, jumlah(`${g.items.length} file`, selesai && `${selesai} selesai`, gagal && `${gagal} gagal`));
  g.buka.setAttribute('aria-expanded', !tertutup.has(nama));
  tampil(g.ul, !tertutup.has(nama)); tampil(g.zip, selesai > 0);
  g.hapus.disabled = g.items.some((i) => i.status === 'jalan');
}

const taruh = (induk, el, n) => { if (induk.children[n] !== el) induk.insertBefore(el, induk.children[n] || null); };

let terakhir = { items: [] };                                // keadaan server apa adanya, termasuk yang menunggu dihapus
function gambarAntrean(semua) {
  terakhir = semua;
  pakaiFormat(semua);
  const k = buangan.size ? { ...semua, items: semua.items.filter((i) => !buangan.has(i.id)) } : semua;
  keadaan = k;
  const per = new Map(k.items.some((i) => !i.folder) ? [['', []]] : []);     // file tanpa folder selalu di atas
  for (const i of k.items) { const a = akar(i); if (!per.has(a)) per.set(a, []); per.get(a).push(i); }
  // Posisi lama dicatat supaya baris yang bergeser meluncur ke tempat barunya.
  const hidup = new Set(k.items.map((i) => i.id)), hilang = [...baris.keys()].filter((id) => !hidup.has(id));
  const tadi = hilang.length ? new Map([...baris.values()].map((b) => [b, b.li.getBoundingClientRect().top])) : null;
  for (const id of hilang) { baris.get(id).li.remove(); baris.delete(id); }
  for (const [nama, g] of kelompok) if (!per.has(nama)) { g.el.remove(); kelompok.delete(nama); }
  let urut = 0, letak = 0;
  for (const [nama, items] of per) {
    if (!kelompok.has(nama)) kelompok.set(nama, buatKelompok(nama));
    const g = kelompok.get(nama);
    g.items = items;
    taruh($('antrean'), g.el, letak++);
    items.forEach((i, n) => {
      const baru = !baris.has(i.id);
      if (baru) baris.set(i.id, buatBaris(i));
      const b = baris.get(i.id);
      isiBaris(b, i); taruh(g.ul, b.li, n);
      if (baru && urut < 12) gerak(b.li, { opacity: 0, transform: 'translateY(10px)' }, { delay: urut++ * 25 });
    });
    gambarKelompok(g, nama);
  }
  if (tadi) for (const [b, atas] of tadi) {
    const beda = b.li.isConnected && b.li.offsetParent ? atas - b.li.getBoundingClientRect().top : 0;
    if (beda) gerak(b.li, { transform: `translateY(${beda}px)` });
  }
  tulis($('basis'), k.basis || '');
  gambarKerja();
}

// ---- pekerjaan: siap, berjalan, selesai ----
let sidikLembar = '';
function gambarLembaran(i) {
  const el = $('lembaran'), total = i.total, per = Math.max(1, Math.ceil(total / 120)), n = total ? Math.ceil(total / per) : 12, sidik = `${i.id}/${n}`;
  if (sidik !== sidikLembar) {
    sidikLembar = sidik;
    el.style.setProperty('--lebar', n <= 40 ? '2.25rem' : '1.625rem');
    el.replaceChildren(...Array.from({ length: n }, () => buat('i')));
    $('aktif-ikon').replaceChildren(ikonFile(ekstensi(i.nama), 56));
    tampil($('k-skala'), per > 1); $('k-skala').textContent = `Satu lembar mewakili ${per} ${i.satuan}.`;
  }
  const sudah = Math.floor(i.selesai / per + (i.selesai === total && total ? 0.999 : 0));
  [...el.children].forEach((x, k) => x.classList.toggle('sudah', k < sudah));
  el.classList.toggle('membaca', !i.selesai);
  el.setAttribute('aria-label', `Kemajuan ${i.nama}`); el.setAttribute('aria-valuemax', total || 1); el.setAttribute('aria-valuenow', i.selesai);
}

// Perkiraan sisa waktu, hanya setelah cukup banyak halaman terbaca untuk dihitung.
let laju = { id: 0 };
function sisaWaktu(i) {
  if (laju.id !== i.id || i.selesai < laju.awal) laju = { id: i.id, awal: i.selesai, sejak: Date.now() };
  const jalan = Date.now() - laju.sejak, n = i.selesai - laju.awal;
  if (n < 3 || jalan < 5000 || i.selesai >= i.total) return '';
  const menit = (jalan / n) * (i.total - i.selesai) / 60000;
  return menit < 1 ? 'kurang dari semenit lagi' : `sekitar ${Math.round(menit)} menit lagi`;
}

let keadaanTadi = '';
function gambarKerja() {
  const k = keadaan, dgn = (...s) => k.items.filter((i) => s.includes(i.status));
  const tunggu = dgn('menunggu'), selesai = dgn('selesai', 'sama'), gagal = dgn('gagal'), aktif = dgn('jalan')[0];
  const mode = !k.items.length ? 'kosong' : k.jalan ? 'jalan' : tunggu.length ? 'siap' : 'selesai';
  const besar = tunggu.reduce((n, i) => n + i.ukuran, 0), jenis = new Map();
  for (const i of tunggu) { const x = i.nama.split('.').pop().toUpperCase(); jenis.set(x, (jenis.get(x) || 0) + 1); }
  const bagian = !k.items.length ? 0 : k.items.reduce((n, i) => n + (beres(i) || i.status === 'gagal' ? 1 : i.status === 'jalan' && i.total ? i.selesai / i.total : 0), 0) / k.items.length;
  const persen = `${Math.floor(bagian * 100)}%`, n = tunggu.length, sisa = aktif && sisaWaktu(aktif);
  let judul, rinci;
  if (mode === 'kosong') [judul, rinci] = [`Ubah dokumen ke ${namaFormat(ke)}`, `${sebutMasuk('dan', ke)}, satu file atau satu folder sekaligus. ${LOKAL ? 'Semuanya diproses di komputer ini.' : 'Semuanya diproses di browser ini, tidak ada yang diunggah.'}`];
  else if (mode === 'siap') [judul, rinci] = [`${n} file siap diubah ke ${namaFormat(ke)}`, `${jumlah(...[...jenis].map(([x, m]) => `${m} ${x}`), ukuran(besar))}.${selesai.length ? ` ${selesai.length} file lain sudah selesai.` : ''}`];
  else if (mode === 'jalan') [judul, rinci] = [`Mengubah ${k.items.length} file ke ${namaFormat(ke)}`, `${LOKAL ? 'Halaman ini boleh ditinggal.' : 'Biarkan halaman ini terbuka.'} File lain masih bisa ditambahkan.`];
  else {
    judul = jumlah(selesai.length && `${selesai.length} file selesai`, gagal.length && `${gagal.length} gagal`);
    const periksa = selesai.filter((i) => i.periksa.length);
    rinci = periksa.length ? `Periksa ${periksa.slice(0, 3).map((i) => `${i.nama} halaman ${[...i.periksa].sort((x, y) => x - y).slice(0, 5).join(', ')}`).join('; ')}: susunannya mungkin tidak rapi.` : selesai.length ? 'Klik nama file untuk membaca hasilnya.' : 'Penyebabnya tertulis di bawah nama file.';
  }
  tulis($('k-judul'), judul); tulis($('k-rinci'), rinci);
  $('kerja').dataset.keadaan = mode;
  if (mode !== keadaanTadi) { if (keadaanTadi) tulis($('siar'), judul); keadaanTadi = mode; }
  tampil($('opsi'), mode === 'kosong' || mode === 'siap'); tampil($('mulai'), mode === 'siap');
  tampil($('ringkasan'), mode === 'jalan' || mode === 'selesai');
  tulis($('ringkasan-judul'), mode === 'jalan' ? 'Kemajuan' : 'Ringkasan');
  for (const id of ['persen', 'maju', 'berhenti']) tampil($(id), mode === 'jalan');
  tampil($('unduh-semua'), mode === 'selesai' && selesai.length > 0); tampil($('bersihkan'), mode === 'selesai' && selesai.length > 0);
  tampil($('ulangi-semua'), mode === 'selesai' && gagal.length > 1);
  tampil($('k-jalan'), mode === 'jalan' && !!aktif);
  if (aktif) {
    gambarLembaran(aktif);
    tulis($('aktif-nama'), aktif.nama);
    tulis($('aktif-rinci'), jumlah(aktif.selesai ? `${aktif.selesai} dari ${aktif.total} ${aktif.satuan} selesai` : k.siapkan || 'Membaca file', sisa));
  }
  tulis($('s-selesai'), selesai.length); tulis($('s-tunggu'), n); tulis($('s-gagal'), gagal.length);
  $('kotak-gagal').classList.toggle('kotak-buruk', gagal.length > 0);
  if (!$('unduh-semua').disabled) tulis($('unduh-semua'), selesai.length > 1 ? `Unduh ${selesai.length} hasil` : 'Unduh hasil');
  tulis($('mulai'), `Ubah ${n} file`);
  tulis($('gambar-rinci'), ke === 'md' ? 'Sebagai file terpisah yang ditautkan' : ke === 'txt' ? 'Teks polos tidak bisa memuat gambar' : 'Dimasukkan ke dalam dokumennya');
  $('o-gambar').disabled = ke === 'txt';
  $('maju').value = bagian;
  tulis($('persen'), persen);
  $('berhenti').disabled = k.berhenti;
  tulis($('berhenti'), k.berhenti ? 'Menghentikan' : 'Hentikan');
  tulis($('n-kerja'), k.jalan ? `Konversi ${persen}` : 'Konversi');
  document.title = k.jalan ? `${persen} ${JUDUL}` : JUDUL;
}

let jeda, tadiJadi = 0, tadiJalan = false, tadiBerhenti = false;
async function segarkan() {
  terakhirSegar = Date.now();
  let k;
  try { k = await ambil('/api/keadaan'); } catch (e) { return urusi(e); }
  gambarAntrean(k);
  const jadi = k.items.filter(beres).length;
  if (k.jalan && jadi > tadiJadi) muatRiwayat();               // hasil langsung masuk ke halaman Hasil
  tadiJadi = jadi;
  if (tadiJalan && !k.jalan) {
    const gagal = k.items.filter((i) => i.status === 'gagal').length;
    kabar(tadiBerhenti ? 'Konversi dihentikan. File yang belum selesai tetap di antrean.' : gagal ? `Konversi berakhir, ${gagal} file gagal.` : 'Semua file selesai dikonversi.');
    muatRiwayat();
  }
  tadiJalan = k.jalan; tadiBerhenti = k.berhenti;
  clearTimeout(jeda);
  if (k.jalan) jeda = setTimeout(segarkan, 300);
}

// ---- riwayat ----
let riwayat = [], dibaca = '', diHasil = false, dikenalHasil = null;
const dipilih = new Set();
const keterangan = (r) => r.ada ? jumlah(r.folder, tanggal(r.waktu)) : `${r.folder}, filenya sudah tidak ada`;
const tersaring = () => { const kata = $('cari').value.trim().toLowerCase(); return riwayat.filter((r) => r.nama.toLowerCase().includes(kata)); };

async function muatRiwayat() {
  try { riwayat = await ambil('/api/riwayat'); } catch (e) { return urusi(e); }
  for (const h of dipilih) if (!riwayat.some((r) => r.hash === h && r.ada)) dipilih.delete(h);
  $('n-hasil').textContent = riwayat.length ? `Hasil ${riwayat.length}` : 'Hasil';
  gambarRiwayat();
}

const AWAL_HARI = () => new Date().setHours(0, 0, 0, 0);
function masa(r) {
  if (!r.ada) return 'File sudah tidak ada';
  const hari = Math.round((AWAL_HARI() - new Date(r.waktu).setHours(0, 0, 0, 0)) / 864e5);
  return hari <= 0 ? 'Hari ini' : hari < 7 ? '7 hari terakhir' : 'Lebih lama';
}

function kartuHasil(r, bisaPilih) {
  const isi = buat(r.ada ? 'a' : 'div', 'hasil-isi', buat('span', 'pasang', ikonFile(ekstensi(r.nama), 44), ikon('kanan'), ikonFile(r.format || 'md', 44)),
    buat('span', '', buat('b', '', r.nama), buat('small', '', r.ada ? jumlah(r.folder, tanggal(r.waktu)) : `${r.folder}, sudah dipindah atau dihapus`)));
  if (r.ada) { isi.href = `#hasil/${r.hash}`; isi.dataset.hash = r.hash; }
  isi.title = r.nama;
  const li = buat('li', `kartu hasil-kartu${r.ada ? '' : ' hilang'}`, isi);
  if (bisaPilih && r.ada) {
    const c = buat('input', '');
    c.type = 'checkbox'; c.checked = dipilih.has(r.hash); c.setAttribute('aria-label', `Pilih ${r.nama}`);
    c.onchange = () => { if (c.checked) dipilih.add(r.hash); else dipilih.delete(r.hash); gambarPilihan(); };
    li.append(c);
  }
  return { li };
}

function gambarRiwayat() {
  const ada = riwayat.filter((r) => r.ada).slice(0, 3);
  tampil($('terbaru'), ada.length > 0);
  $('terbaru-isi').replaceChildren(...ada.map((r) => kartuHasil(r, false).li));
  const cocok = tersaring(), per = new Map(['Hari ini', '7 hari terakhir', 'Lebih lama', 'File sudah tidak ada'].map((m) => [m, []]));
  const baru = [];
  for (const r of cocok) per.get(masa(r)).push(r);
  $('daftar').replaceChildren(...[...per].filter(([, isi]) => isi.length).map(([nama, isi]) => buat('section', '', buat('h2', '', nama), buat('ul', 'kisi', ...isi.map((r) => {
    const { li } = kartuHasil(r, true);
    if (dikenalHasil && r.ada && !dikenalHasil.has(r.hash + r.waktu)) baru.push(li);
    return li;
  })))));
  baru.forEach((li, n) => gerak(li, { opacity: 0, transform: 'translateY(8px)' }, { delay: n * 25 }));
  dikenalHasil = new Set(riwayat.map((r) => r.hash + r.waktu));
  tampil($('riwayat-kosong'), !cocok.length); tampil($('pilih-baris'), cocok.length > 0);
  $('cari').parentElement.classList.toggle('hidden', !riwayat.length);
  $('riwayat-teks').textContent = riwayat.length ? 'Tidak ada nama file yang cocok.' : 'Belum ada hasil. Dokumen yang sudah diubah terkumpul di sini.';
  tampil($('riwayat-kosong').querySelector('a'), !riwayat.length);
  gambarPilihan();
}

function gambarPilihan() {
  const tampak = tersaring().filter((r) => r.ada), n = dipilih.size, dalam = tampak.filter((r) => dipilih.has(r.hash)).length;
  $('semua').checked = dalam > 0 && dalam === tampak.length; $('semua').indeterminate = dalam > 0 && dalam < tampak.length;
  $('semua').disabled = !tampak.length;
  $('terpilih').textContent = n ? `${n} dipilih` : 'Pilih semua';
  tampil($('unduh-pilihan'), n > 0);
}

marked.use({ renderer: { image({ href, text }) {
  const e = buat('img');
  let nama = href; try { nama = decodeURIComponent(href); } catch { /* nama apa adanya */ }
  e.dataset.nama = nama; e.alt = text || 'Gambar dari dokumen';
  return e.outerHTML;
} } });

async function baca(hash) {
  const r = riwayat.find((x) => x.hash === hash);
  $('judul').textContent = r?.nama || 'Hasil tidak ditemukan';
  $('rincian').textContent = r?.ada ? `${keterangan(r)}${r.gambar ? `, ${r.gambar} gambar` : ''}` : 'File hasilnya sudah dipindah atau dihapus. Konversi ulang file aslinya untuk membuatnya lagi.';
  tampil($('alat'), !!r?.ada); tampil($('terpotong'), false);
  $('baca-ikon').replaceChildren(ikonFile(r?.format || 'md', 52));
  $('isi').replaceChildren(); $('mentah').textContent = ''; gambarKerangka();
  if (!r?.ada) return;
  let p;
  try { p = await ambil(`/api/hasil/${hash}`); } catch (e) { return urusi(e); }
  if (dibaca !== hash) return;
  tampil($('terpotong'), p.terpotong);
  $('mentah').textContent = p.teks;
  const isi = DOMPurify.sanitize(marked.parse(p.teks), { RETURN_DOM_FRAGMENT: true, FORBID_TAGS: ['style', 'form', 'input', 'button', 'iframe', 'video', 'audio'], FORBID_ATTR: ['src', 'srcset', 'style', 'id', 'class'] });
  for (const g of isi.querySelectorAll('img')) {
    g.loading = 'lazy';
    g.onerror = () => { g.replaceWith(buat('p', 'redup', `Gambar ${g.dataset.nama || ''} tidak ditemukan.`)); };
    g.src = LOKAL ? `/api/gambar/${hash}/${encodeURIComponent(g.dataset.nama || '')}` : window.mesinPeramban.gambar(hash, g.dataset.nama || '');
  }
  for (const a of isi.querySelectorAll('a')) {
    if (/^https?:/i.test(a.getAttribute('href') || '')) { a.target = '_blank'; a.rel = 'noopener noreferrer'; } else a.removeAttribute('href');
  }
  $('isi').replaceChildren(isi);
  gambarKerangka();
}

// Isi dokumen: daftar judul di samping, yang sedang dibaca disorot.
let pengamat;
function gambarKerangka() {
  pengamat?.abort();
  const judul = [...$('isi').querySelectorAll('h1, h2, h3')], atas = Math.min(...judul.map((h) => +h.tagName[1]));
  tampil($('kerangka'), judul.length > 1);
  const tombol = judul.map((h) => {
    const t = buat('button', '', h.textContent);
    t.type = 'button';
    t.onclick = () => { pakaiCara('jadi'); h.tabIndex = -1; h.scrollIntoView({ behavior: tenang.matches ? 'auto' : 'smooth' }); h.focus({ preventScroll: true }); };
    return t;
  });
  $('kerangka-isi').replaceChildren(...judul.map((h, n) => buat('li', +h.tagName[1] > atas ? 'dalam' : '', tombol[n])));
  if (judul.length < 2) return;
  const sorot = () => {
    const kini = Math.max(0, judul.findLastIndex((h) => h.getBoundingClientRect().top <= 140));
    tombol.forEach((t, n) => { if (n === kini) t.setAttribute('aria-current', 'true'); else t.removeAttribute('aria-current'); });
  };
  pengamat = new AbortController();
  let bingkai = 0;
  addEventListener('scroll', () => { bingkai ||= requestAnimationFrame(() => { bingkai = 0; sorot(); }); }, { passive: true, signal: pengamat.signal });
  sorot();
}

function pakaiCara(c) {
  for (const n of ['jadi', 'teks']) $(`lihat-${n}`).setAttribute('aria-pressed', n === c);
  tampil($('isi'), c === 'jadi'); tampil($('mentah'), c === 'teks');
}

// ---- berpindah antara Konversi, Hasil, dan satu dokumen ----
function susun() {
  document.body.dataset.tampak = dibaca ? 'baca' : diHasil ? 'hasil' : 'kerja';
  tampil($('baca'), !!dibaca);
  for (const [n, ya] of [['kerja', !diHasil], ['hasil', diHasil]]) if (ya) $(`n-${n}`).setAttribute('aria-current', 'page'); else $(`n-${n}`).removeAttribute('aria-current');
}

const gulir = {};                                            // posisi gulir terakhir tiap tampilan
async function pindah(e) {
  if (location.hash === '#isi-utama') return;
  const hash = /^#hasil\/(\w+)/.exec(location.hash)?.[1] || '', keHasil = /^#hasil/.test(location.hash);
  if (hash === dibaca && keHasil === diHasil) return susun();
  if (!dibaca) gulir[diHasil ? 'hasil' : 'kerja'] = scrollY;
  const dari = dibaca;
  dibaca = hash; diHasil = keHasil;
  if (hash && !riwayat.some((r) => r.hash === hash)) await muatRiwayat();
  if (document.startViewTransition && !tenang.matches) await document.startViewTransition(susun).updateCallbackDone; else susun();
  if (hash) { scrollTo(0, 0); await baca(hash); if (e) $('judul').focus({ preventScroll: true }); return; }
  scrollTo(0, gulir[diHasil ? 'hasil' : 'kerja'] || 0);
  const asal = dari && $('daftar').querySelector(`a[data-hash="${dari}"]`);
  if (e) (asal || $(diHasil ? 'rak-judul' : 'k-judul')).focus({ preventScroll: !asal });    // kembali ke baris yang tadi dibuka
}
addEventListener('hashchange', pindah);

// ---- pemasangan ----
for (const b of document.querySelectorAll('[data-pilih]')) b.onclick = () => $(`i-${b.dataset.pilih}`).click();
for (const id of ['i-file', 'i-folder']) $(id).onchange = (e) => {
  const daftar = [...e.target.files].map((file) => ({ file, jalur: file.webkitRelativePath || file.name }));
  e.target.value = '';
  if (daftar.length) tambah(daftar); else kabar('Folder itu kosong.');
};
$('unggah-batal').onclick = () => unggahan?.batal.abort();
$('unduh-semua').onclick = (e) => unduh(e.currentTarget, { ids: keadaan.items.filter(beres).map((i) => i.id) });
$('bersihkan').onclick = () => {
  const ids = keadaan.items.filter(beres).map((i) => i.id);
  keluarkan(ids, `${ids.length} file dikeluarkan dari antrean. Hasilnya tetap ada di halaman Hasil.`);
};
$('ulangi-semua').onclick = () => kirim('/api/mulai', { ...pilihan(), ulangi: keadaan.items.filter((i) => i.status === 'gagal').map((i) => i.id) });
$('opsi').onsubmit = async (e) => { e.preventDefault(); await tuntaskan(); await kirim('/api/mulai', pilihan()); if (keadaan.jalan) $('berhenti').focus(); };
$('berhenti').onclick = () => { tadiBerhenti = true; kirim('/api/berhenti', {}); };
$('opsi').onchange = () => { try { localStorage.pilihan = JSON.stringify(pilihan()); } catch { /* tetap jalan tanpa disimpan */ } };
try { ke = localStorage.ke || ke; } catch { /* belum pernah disimpan */ }
try {
  const p = JSON.parse(localStorage.pilihan);
  $('o-gambar').checked = p.gambar; $('o-ocr').checked = p.ocr;
  document.querySelector(`[name=lama][value=${p.baru ? 'baru' : 'timpa'}]`).checked = true;
} catch { /* belum pernah disimpan */ }

$('cari').oninput = gambarRiwayat;
$('semua').onchange = () => { for (const r of tersaring()) if (r.ada) { if ($('semua').checked) dipilih.add(r.hash); else dipilih.delete(r.hash); } gambarRiwayat(); };
$('unduh-pilihan').onclick = (e) => unduh(e.currentTarget, { hashes: [...dipilih] });
$('unduh').onclick = (e) => unduh(e.currentTarget, { hashes: [dibaca] });
$('salin').onclick = async () => {
  try { const t = await (await minta(`/api/teks/${dibaca}`)).text(); await navigator.clipboard.writeText(t); kabar('Teks disalin.'); }
  catch (e) { if (!(e instanceof Putus)) kabar('Tidak bisa menyalin. Unduh filenya, lalu salin dari sana.'); }
};
$('buka-folder').onclick = () => ambil('/api/buka', { hash: dibaca }).catch(urusi);
$('basis').onclick = () => ambil('/api/buka', {}).catch(urusi);
$('lihat-jadi').onclick = () => pakaiCara('jadi');
$('lihat-teks').onclick = () => pakaiCara('teks');

addEventListener('keydown', (e) => { if (e.key === 'Escape' && dibaca) location.hash = '#hasil'; });

// Pintasan: garis miring untuk mencari hasil, dan tempel file dari File Explorer.
addEventListener('keydown', (e) => {
  if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input:not([type=checkbox], [type=radio]), textarea, select')) return;
  e.preventDefault();
  if (dibaca || !diHasil) { location.hash = '#hasil'; setTimeout(() => $('cari').focus(), 300); } else $('cari').focus();
});
addEventListener('paste', (e) => {
  const file = [...(e.clipboardData?.files || [])];
  if (file.length) { e.preventDefault(); tambah(file.map((f) => ({ file: f, jalur: f.name }))); }
});
addEventListener('pagehide', () => tuntaskan({ keepalive: true }));

let lapisTarik = 0;
const bawaFile = (e) => e.dataTransfer?.types.includes('Files');
const lepas = () => { lapisTarik = 0; $('jatuh').classList.remove('tampak'); };
addEventListener('dragenter', (e) => { if (bawaFile(e)) { lapisTarik++; $('jatuh').classList.add('tampak'); } });
addEventListener('dragleave', (e) => { if (bawaFile(e) && --lapisTarik <= 0) lepas(); });
addEventListener('dragover', (e) => { if (bawaFile(e)) e.preventDefault(); });
addEventListener('drop', async (e) => {
  if (!bawaFile(e)) return;
  e.preventDefault(); lepas();
  const entri = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);   // harus diambil sebelum await
  const hasil = [];
  try { for (const x of entri) await telusuri(x, '', hasil); } catch { kabar('Sebagian isi folder tidak bisa dibaca.'); }
  tambah(hasil);
});
addEventListener('beforeunload', (e) => { if (unggahan) e.preventDefault(); });

pakaiCara('jadi');
Promise.all([segarkan(), muatRiwayat()]).then(() => pindah());
