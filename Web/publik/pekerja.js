// Mesin konversi yang berjalan di dalam browser: Python (Pyodide), Pandoc, dan Typst.
// Semua pustaka diambil dari alamat berversi tetap; isi file pengguna tidak pernah dikirim ke mana pun.

const WASI_SHIM = 'https://cdn.jsdelivr.net/npm/@bjorn3/browser_wasi_shim@0.4.2/+esm';
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v314.0.3/full/';
const PANDOC = { url: 'https://unpkg.com/pandoc-wasm@1.2.0/src/pandoc.wasm', nama: 'Pandoc', besar: 62515002, sidik: 'ecd6fe2ec6a0f6a7ed6240f4df1d8aa4c6b42872cba0bf8d8b0c02f121dcd9ec' };
const TYPST = 'https://cdn.jsdelivr.net/npm/@myriaddreamin/typst-ts-web-compiler@0.7.0/pkg/typst_ts_web_compiler';
const TYPST_WASM = { url: `${TYPST}_bg.wasm`, nama: 'pembuat PDF', besar: 28325178, sidik: '1fc968438a672366dfec39c96c842c26ed29caff4eb1bcaab19a6c60867de5fd' };
const HURUF_KANTOR = 'https://cdn.jsdelivr.net/npm/@expo-google-fonts/';     // seukuran Times New Roman, Arial, Courier New, Calibri, Cambria
const HURUF = 'https://cdn.jsdelivr.net/gh/typst/typst-assets@v0.13.1/files/fonts/';
const RODA = [
  'https://files.pythonhosted.org/packages/01/fc/a4977b84f9a7e70aac4c9beed55d4693b985cef89fab7d49c896335bf158/pymupdf4llm-1.27.2.2-py3-none-any.whl',
  'https://files.pythonhosted.org/packages/40/44/4a5f08c96eb108af5cb50b41f76142f0afa346dfa99d5296fe7202a11854/tabulate-0.9.0-py3-none-any.whl',
  'https://files.pythonhosted.org/packages/71/4d/4041fddff079a2cd0c87612afe74a16d2cf032b2aa73ecddbc6bca2a04fe/pdf2docx-0.5.13-py3-none-any.whl',
  'https://files.pythonhosted.org/packages/d0/00/1e03a4989fa5795da308cd774f05b704ace555a70f9bf9d3be057b680bcf/python_docx-1.2.0-py3-none-any.whl',
];

const kabari = (teks) => postMessage({ jenis: 'siapkan', teks });
const sekali = (fn) => { let janji; return () => (janji ??= fn().catch((e) => { janji = null; throw e; })); };

// Unduhan besar disimpan di Cache Storage, jadi kunjungan berikutnya tidak mengunduh lagi.
async function ambilBesar({ url, nama, besar, sidik }) {
  const laci = await caches.open('mesin').catch(() => null);
  const ada = await laci?.match(url);
  if (ada) return ada.arrayBuffer();
  const r = await fetch(url);
  if (!r.ok) throw new Error(`gagal mengunduh ${nama}`);
  const isi = new Uint8Array(besar), pembaca = r.body.getReader();
  let n = 0;
  for (;;) {
    const { done, value } = await pembaca.read();
    if (done) break;
    if (n + value.length > besar) throw new Error(`${nama} tidak sesuai`);
    isi.set(value, n); n += value.length;
    kabari(`Menyiapkan ${nama}, ${Math.floor(n / besar * 100)}%. Hanya sekali di browser ini.`);
  }
  const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', isi))].map((b) => b.toString(16).padStart(2, '0')).join('');
  if (hash !== sidik) throw new Error(`${nama} tidak sesuai`);
  await laci?.put(url, new Response(isi, { headers: { 'Content-Type': 'application/wasm' } })).catch(() => {});
  return isi.buffer;
}

const pandoc = sekali(async () => {
  const { Directory, File, OpenFile, PreopenDirectory, ConsoleStdout, WASI } = await import(WASI_SHIM);
  const berkas = new Map(), args = ['pandoc.wasm', '+RTS', '-H64m', '-RTS'];
  const wasi = new WASI(args, [], [new OpenFile(new File([])), ConsoleStdout.lineBuffered(() => {}), ConsoleStdout.lineBuffered((t) => console.warn(t)), new PreopenDirectory('/', berkas)], { debug: false });
  const { instance } = await WebAssembly.instantiate(await ambilBesar(PANDOC), { wasi_snapshot_preview1: wasi.wasiImport });
  const x = instance.exports, mem = () => new DataView(x.memory.buffer);
  const taruh = (b, ekor = 0) => { const p = x.malloc(b.length + ekor); new Uint8Array(x.memory.buffer, p, b.length + ekor).fill(0).set(b); return p; };
  wasi.initialize(instance);
  x.__wasm_call_ctors();
  const argc = x.malloc(4), argv = x.malloc(4 * (args.length + 1)), pargv = x.malloc(4);
  mem().setUint32(argc, args.length, true);
  args.forEach((a, i) => { const p = taruh(new TextEncoder().encode(a), 1); mem().setUint32(argv + 4 * i, p, true); });
  mem().setUint32(argv + 4 * args.length, 0, true); mem().setUint32(pargv, argv, true);
  x.hs_init_with_rtsopts(argc, pargv);
  // Dipanggil langsung dari Python, jadi harus selesai tanpa menunggu. masuk: [[nama, bytes], ...]
  return (opsiJson, masuk) => {
    const opsi = JSON.parse(opsiJson), hasil = [];
    berkas.clear();
    for (const n of ['stdin', 'stdout', 'stderr', 'warnings']) berkas.set(n, new File([]));
    for (const [n, isi] of masuk) berkas.set(n, new File(isi, { readonly: true }));
    const awal = new Set(berkas.keys());
    if (opsi['output-file']) berkas.set(opsi['output-file'], new File([]));
    const b = new TextEncoder().encode(opsiJson);
    x.convert(taruh(b), b.length);
    const kumpul = (peta, induk) => { for (const [n, f] of peta) if (f instanceof Directory) kumpul(f.contents, `${induk}${n}/`); else if (induk || !awal.has(n)) hasil.push([induk + n, f.data]); };
    kumpul(berkas, '');
    return [berkas.get('stdout').data, new TextDecoder().decode(berkas.get('stderr').data), hasil];
  };
});

const typst = sekali(async () => {
  const huruf = ['DejaVuSansMono-Bold.ttf', 'DejaVuSansMono.ttf', 'LibertinusSerif-Bold.otf', 'LibertinusSerif-BoldItalic.otf', 'LibertinusSerif-Italic.otf', 'LibertinusSerif-Regular.otf', 'NewCMMath-Regular.otf'].map((h) => HURUF + h);
  for (const [f, v] of [['tinos', '0.4.2'], ['arimo', '0.4.3'], ['cousine', '0.4.3'], ['carlito', '0.4.1'], ['caladea', '0.4.2']]) {
    for (const g of ['400Regular', '400Regular_Italic', '700Bold', '700Bold_Italic']) huruf.push(`${HURUF_KANTOR}${f}@${v}/${g}/${f[0].toUpperCase()}${f.slice(1)}_${g}.ttf`);
  }
  const [m, wasm, ...isi] = await Promise.all([import(`${TYPST}.mjs`), ambilBesar(TYPST_WASM), ...huruf.map(async (h) => {
    const r = await fetch(h);
    if (!r.ok) throw new Error('gagal mengunduh huruf');
    return new Uint8Array(await r.arrayBuffer());
  })]);
  await m.default({ module_or_path: wasm });
  const b = new m.TypstCompilerBuilder();
  b.set_dummy_access_model();
  for (const h of isi) await b.add_raw_font(h);
  const mesin = await b.build();
  return (sumber, gambar) => {
    mesin.reset(); mesin.reset_shadow();
    mesin.add_source('/utama.typ', sumber);
    for (const [n, g] of gambar) mesin.map_shadow(`/${n}`, g);
    const r = mesin.compile('/utama.typ', undefined, 'pdf', 2);
    if (r instanceof Uint8Array) return r;
    if (r?.result) return r.result;
    throw new Error(`Typst: ${JSON.stringify(r?.diagnostics ?? r).slice(0, 800)}`);
  };
});

const jembatan = {};       // yang bisa dipanggil dari mesin_publik.py
const python = sekali(async () => {
  kabari('Menyiapkan mesin konversi. Hanya sekali di browser ini.');
  const { loadPyodide } = await import(`${PYODIDE}pyodide.mjs`);
  const py = await loadPyodide({ indexURL: PYODIDE });
  py.registerJsModule('jembatan', jembatan);
  py.FS.mkdirTree('/mesin');
  await py.loadPackage('lxml', { messageCallback: () => {} });
  await Promise.all(['pdf_ipynb_to_md.py', 'dokumen.py', 'gaya.py', 'tata_pdf.py', 'dokumen.css', 'acuan.docx', 'mesin_publik.py'].map(async (n) => {
    const r = await fetch(`mesin/${n}`);
    if (!r.ok) throw new Error(`gagal mengunduh ${n}`);
    py.FS.writeFile(`/mesin/${n}`, new Uint8Array(await r.arrayBuffer()));
  }));
  return py;
});
// PyMuPDF paling besar dan hanya perlu untuk PDF.
const pymupdf = sekali(async () => {
  const py = await python();
  kabari('Menyiapkan pembaca PDF. Hanya sekali di browser ini.');
  await py.loadPackage(['pymupdf', 'tqdm', 'numpy', 'opencv-python', 'fonttools', 'typing-extensions', ...RODA], { messageCallback: () => {} });
});

async function ubah({ id, nama, ke, gambar, data }) {
  const jenis = nama.split('.').pop().toLowerCase();
  const py = await python();
  if (jenis === 'pdf') await pymupdf();
  jembatan.pandoc = await pandoc();
  if (ke === 'pdf') jembatan.typst = await typst();
  jembatan.maju = (selesai, total) => postMessage({ jenis: 'maju', id, selesai, total });
  kabari('');
  const isi = py.toPy(new Uint8Array(data));
  try {
    const [files, teks, periksa] = py.runPython('import sys; sys.path[:0] = [] if "/mesin" in sys.path else ["/mesin"]\nimport mesin_publik; mesin_publik.ubah')(nama, isi, ke, gambar);
    postMessage({ jenis: 'selesai', id, files, teks, periksa });
  } finally { isi.destroy(); }
}

let antre = Promise.resolve();
onmessage = ({ data: d }) => {
  if (d.jenis === 'siap') { python().then(pandoc).then(() => kabari('')).catch(() => {}); return; }
  antre = antre.then(() => ubah(d)).catch((e) => {
    console.error(e);
    const baris = String(e.message || e).trim().split('\n').pop(), galat = /^(?:[\w.]*\.)?(ValueError|RuntimeError|TimeoutError): (.*)$/.exec(baris);
    const jaringan = /gagal mengunduh|fetch|import|network/i.test(baris);
    postMessage({ jenis: 'gagal', id: d.id, pesan: galat ? galat[2] : jaringan ? 'Mesin konversinya tidak berhasil diunduh. Periksa internet, lalu ulangi.' : /memory/i.test(baris) ? 'File ini terlalu besar untuk diproses di browser. Coba versi yang dipasang di komputer.' : 'File ini tidak bisa diubah. Mungkin rusak atau formatnya tidak biasa.' });
  });
};
