import argparse
import base64
import hashlib
import json
import math
import multiprocessing as mp
import os
import queue
import re
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import quote, unquote

# Skrip memakai mode klasik pymupdf4llm. Modul layout (dan model ONNX-nya) tidak dimuat supaya
# tiap proses pembaca halaman mulai lebih cepat dan lebih hemat memori.
sys.modules.setdefault('pymupdf.layout', None)

import pymupdf
import pymupdf4llm
from tqdm import tqdm

if hasattr(pymupdf4llm, 'use_layout'):
    pymupdf4llm.use_layout(False)

BASE = Path(__file__).resolve().parent
INPUT = BASE / 'Input Baru'
HASIL = BASE / 'Hasil'
ARSIP = BASE / 'Arsip Input'
INDEX = BASE / 'index.json'
SUPPORTED = {'.pdf', '.ipynb'}

MODES = {1: (False, False), 2: (True, False), 3: (True, True), 4: (False, True)}
MODE_LABELS = {
    1: 'Markdown saja',
    2: 'Markdown + gambar terpisah',
    3: 'Markdown + gambar terpisah + teks OCR',
    4: 'Markdown + teks OCR (gambar tidak disimpan)',
}
DEFAULT_MODE = 3

PAGE_TIMEOUT = 60
MAX_WORKERS = max(1, min(6, (os.cpu_count() or 2) // 2))  # proses pembaca halaman per PDF
WORKER_RAM_MB = 350     # RAM bebas yang harus tersedia untuk tiap proses tambahan
PAGES_PER_WORKER = 8    # satu proses tambahan untuk tiap 8 halaman, supaya PDF pendek tidak boros

# Pemeriksaan kelengkapan teks per halaman: kata di hasil markdown dibanding kata di halaman asli.
TEXT_MIN_RATIO = 0.85   # di bawah ini = teks dianggap hilang, coba mode lain
TEXT_CHECK_MIN = 15     # halaman dengan kata lebih sedikit dari ini tidak diperiksa

# Mode pymupdf4llm yang dicoba berurutan. Gambar ditangani sendiri, jadi ignore_images selalu aktif.
MD_MODES = [
    {'ignore_images': True},
    {'ignore_images': True, 'ignore_graphics': True},
    {'ignore_images': True, 'ignore_graphics': True, 'table_strategy': None},
]

OCR_MIN_CONF = 0.6
OCR_MIN_CHARS = 20
OCR_PAGE_DPI = 200
OCR_NOISY_LINES = 40    # teks OCR lebih dari ini (diagram/bagan) diberi catatan: urutannya bisa acak

# Deteksi halaman vs gambar (PDF). Ubah angka ini kalau hasilnya masih meleset.
PAGE_TEXT_MIN = 30      # < jumlah karakter ini = halaman dianggap tanpa teks (scan/gambar utuh)
FIG_BG_AREA = 0.85      # gambar/grafik seluas >= 85% halaman = latar/dekorasi, bukan figur
MARGIN_TOP = 0.12       # figur yang seluruhnya di 12% teratas halaman = kop/dekorasi, diabaikan
MARGIN_BOTTOM = 0.10    # idem untuk 10% terbawah (footer)
REPEAT_FRAC = 0.4       # gambar yang muncul di >= 40% halaman (min. 3) = logo/dekorasi berulang
FIG_DPI = 150           # resolusi gambar potongan (figur) di halaman teks
FIG_MIN_AREA = 0.03     # figur lebih kecil dari 3% luas halaman diabaikan
VEC_MIN_AREA = 0.08     # grafik vektor minimal 8% luas halaman
VEC_MAX_WORDS = 40      # klaster garis dengan kata lebih banyak = tabel/kotak teks, bukan gambar
FIG_PAD = 8             # margin (pt) di sekeliling figur agar tidak kepotong
MERGE_GAP = 12          # klaster/gambar yang berdekatan (pt) digabung jadi satu figur

IMG_RE = re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')
DATA_URI_RE = re.compile(r'!\[([^\]]*)\]\(data:image/([\w.+-]+);base64,([^)]+)\)')
ATTACH_RE = re.compile(r'!\[([^\]]*)\]\(attachment:([^)]+)\)')
ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')
URL_RE = re.compile(r'https?://[^\s<>\[\]*]*[^\s<>\[\]*).,;:!?]')
ITALIC_GLUE_RE = re.compile(r'(?<!\w)_([^\s_<](?:[^_\n<]*[^\s_<])?)_(?=[A-Za-z])')
HEADING_RE = re.compile(r'^(#{1,6})[ \t]+(?:\*\*(.+?)\*\*|(.+?))[ \t]*$')
LINK_RE = re.compile(r'(?<!!)(?:<u>)?\[([^\]\n]*)\]\(([^)\s]*)\)(?:</u>)?')

_engine = None


class Batal(Exception):
    """Konversi dihentikan oleh pengguna."""


def log(pesan):
    """Pesan status. Aplikasi desktop mengganti fungsi ini dengan miliknya."""
    tqdm.write(pesan)


def set_base(path):
    """Pindahkan folder kerja (Input Baru, Hasil, Arsip Input, index.json) ke lokasi lain."""
    global BASE, INPUT, HASIL, ARSIP, INDEX
    BASE = Path(path).resolve()
    INPUT, HASIL, ARSIP = BASE / 'Input Baru', BASE / 'Hasil', BASE / 'Arsip Input'
    INDEX = BASE / 'index.json'


def ocr_text(path):
    global _engine
    if _engine is None:
        from rapidocr import RapidOCR
        _engine = RapidOCR(params={'Global.log_level': 'critical'})
    r = _engine(str(path))
    txts, scores = r.txts or (), r.scores or ()
    text = '\n'.join(t for t, c in zip(txts, scores) if c >= OCR_MIN_CONF).strip()
    return text if len(text) >= OCR_MIN_CHARS else ''


def quote_block(text):
    lines = text.splitlines()
    head = '**Teks OCR:**'
    if len(lines) > OCR_NOISY_LINES:
        head = '**Teks OCR (gambar berisi banyak kotak teks, urutan baris bisa acak):**'
    return '\n'.join('> ' + ln for ln in [head] + lines)


def _link(m):
    """Tautan PDF: pakai URL yang tampil di halaman, ditandai <...>. Tujuan tautan tersembunyi di
    PDF (sering sisa tautan lama di atas kata biasa seperti "ke" atau "di") tidak dipakai, dan
    kata di sekitar URL yang ikut terbawa kotak tautan dikembalikan sebagai teks biasa."""
    text = m.group(1)
    u = URL_RE.search(text)
    if not u:
        return text
    return text[:u.start()] + f'<{u.group(0)}>' + text[u.end():]


def clean_md(md):
    md = re.sub('[\u200b-\u200d\u2060\ufeff]', '', md)
    md = LINK_RE.sub(_link, md)
    md = re.sub(r'</?u>', '', md)
    md = re.sub(r'(<https?://[^>\s]+>) +([.,;])', r'\1\2', md)
    md = ITALIC_GLUE_RE.sub(r'_\1_ ', md)
    lines = md.split('\n')
    for k, ln in enumerate(lines):
        if ln.strip() != '****':
            ln = re.sub(r'\*\*\*\*[ \t]*', '', ln)
        h = HEADING_RE.match(ln)
        if h:
            text = re.sub(r'\s{2,}', ' ', (h.group(2) or h.group(3)).replace('**', '').strip())
            level = '#' if re.match(r'BAB\b', text) else h.group(1)
            ln = f'{level} {text}'
        lines[k] = ln
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines))


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_index():
    if not INDEX.exists():
        return {}
    try:
        return json.loads(INDEX.read_text(encoding='utf-8'))
    except ValueError:
        rusak = INDEX.with_name(f'index.rusak-{datetime.now():%Y%m%d_%H%M%S}.json')
        INDEX.replace(rusak)
        log(f'[PERINGATAN] index.json rusak, disimpan sebagai {rusak.name}. Catatan dimulai dari kosong.')
        return {}


def _replace(src, dst):
    """os.replace, dicoba ulang sebentar karena antivirus Windows kadang mengunci file baru."""
    for k in range(10):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if k == 9:
                raise
            time.sleep(0.1)


def save_index(idx):
    """Tulis ke file sementara dulu, supaya index.json tidak terpotong kalau proses mati."""
    tmp = INDEX.with_name('index.json.tmp')
    tmp.write_text(json.dumps(idx, indent=2, ensure_ascii=False), encoding='utf-8')
    _replace(tmp, INDEX)


def _lengkap(folder, files):
    return bool(files) and all((folder / f).is_file() for f in files)


def repair_index():
    """Betulkan catatan yang menunjuk lokasi lama. Hanya diubah kalau tepat satu folder di
    'Hasil n' yang sama berisi semua filenya. Catatan sebelum diubah disimpan sebagai cadangan."""
    idx = load_index()
    hilang = {h: v for h, v in idx.items() if not _lengkap(BASE / v['dir'], v['files'])}
    if not hilang or not HASIL.is_dir():
        return 0
    lokasi = {}
    dicari = {v['files'][0] for v in hilang.values() if v['files']}
    for f in HASIL.rglob('*'):
        if f.name in dicari and f.is_file():
            lokasi.setdefault(f.name, []).append(f.parent)
    n = 0
    for v in hilang.values():
        if not v['files']:
            continue
        parts = re.split(r'[\\/]', v['dir'])
        nomor = next((p for p in parts if re.fullmatch(r'Hasil \d+', p)), None)
        calon = [d for d in lokasi.get(v['files'][0], [])
                 if hasil_root(d).name == nomor and _lengkap(d, v['files'])]
        if len(calon) > 1:
            calon = [d for d in calon if d.name == parts[-1]]
        if len(calon) == 1:
            v['dir'] = str(calon[0].relative_to(BASE))
            n += 1
    if n:
        shutil.copy2(INDEX, INDEX.with_name(f'index.cadangan-{datetime.now():%Y%m%d_%H%M%S}.json'))
        save_index(idx)
        log(f'{n} catatan di index.json dibetulkan ke lokasi hasil yang sebenarnya.')
    return n


def next_hasil_dir():
    dirs = HASIL.iterdir() if HASIL.is_dir() else []
    nums = [int(m.group(1)) for d in dirs
            if d.is_dir() and (m := re.fullmatch(r'Hasil (\d+)', d.name))]
    return HASIL / f'Hasil {max(nums, default=0) + 1}'


def hasil_root(target):
    """Folder 'Hasil n' tempat target berada."""
    for q in (target, *target.parents):
        if re.fullmatch(r'Hasil \d+', q.name):
            return q
    return target


def migrate_hasil():
    old = [d for d in BASE.iterdir()
           if d.is_dir() and re.fullmatch(r'Hasil \d+', d.name)]
    if not old:
        return
    HASIL.mkdir(exist_ok=True)
    for d in old:
        if not (HASIL / d.name).exists():
            shutil.move(str(d), str(HASIL / d.name))
    idx = load_index()
    changed = False
    for v in idx.values():
        parts = re.split(r'[\\/]', v['dir'])
        if (parts and re.fullmatch(r'Hasil \d+', parts[0])
                and not (BASE / parts[0]).exists() and (HASIL / parts[0]).exists()):
            v['dir'] = str(Path('Hasil', *parts))
            changed = True
    if changed:
        save_index(idx)
    print(f'Folder hasil lama dipindah ke "{HASIL.name}\\".')


def mime_ext(sub):
    return {'jpeg': 'jpg', 'svg+xml': 'svg'}.get(sub, sub.split('+')[0])


def fence(text, lang=''):
    return f'```{lang}\n{text.rstrip()}\n```'


def _md_job(doc, hdr, i, mode):
    extra = MD_MODES[mode]
    try:
        return pymupdf4llm.to_markdown(doc, pages=[i], hdr_info=hdr, write_images=False, **extra)
    except TypeError:
        extra = {k: v for k, v in extra.items() if k != 'ignore_images'}
        return pymupdf4llm.to_markdown(doc, pages=[i], hdr_info=hdr, write_images=False, **extra)


def _render_job(doc, i, repeated, img_dir):
    names = []
    page = doc[i]
    for k, (rect, dpi) in enumerate(plan_page(page, repeated), 1):
        name = f'p{i + 1:04d}_{k:02d}.png'
        page.get_pixmap(dpi=dpi, clip=rect).save(str(Path(img_dir) / name))
        names.append(name)
    return names


def _page_worker(conn):
    doc = hdr = None
    while True:
        try:
            msg = conn.recv()
        except EOFError:
            return
        if msg is None:
            return
        job, *args = msg
        try:
            if job == 'buka':
                if doc is not None:
                    doc.close()
                doc = pymupdf.open(args[0]) if args[0] else None
                hdr, out = args[1], None
            elif job == 'md':
                out = _md_job(doc, hdr, *args)
            elif job == 'teks':
                out = doc[args[0]].get_text('text', sort=True)
            else:
                out = _render_job(doc, *args)
            conn.send(('ok', out))
        except Exception as e:
            conn.send(('err', f'{type(e).__name__}: {e}'))


def _ram_bebas_mb():
    """RAM yang masih bebas, atau None kalau tidak bisa diketahui (bukan Windows)."""
    if sys.platform != 'win32':
        return None
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [('panjang', ctypes.c_ulong), ('beban', ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ('total', 'bebas', 'c', 'd', 'e', 'f', 'g')]
    st = Status()
    st.panjang = ctypes.sizeof(st)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    return st.bebas // (1 << 20)


def jumlah_pekerja(halaman):
    """Banyaknya proses pembaca: dibatasi jumlah halaman, inti CPU, dan RAM yang masih bebas."""
    n = min(MAX_WORKERS, math.ceil(halaman / PAGES_PER_WORKER))
    ram = _ram_bebas_mb()
    if ram is not None:
        n = min(n, len(_siaga) + ram // WORKER_RAM_MB)
    return max(1, n)


_siaga = []     # proses pembaca yang menganggur, dipakai lagi untuk PDF berikutnya


def lepas_pekerja():
    """Tutup proses pembaca yang menganggur, supaya memorinya kembali."""
    while _siaga:
        proc, conn = _siaga.pop()
        proc.terminate()
        proc.join(5)
        conn.close()


class PageRunner:
    """Satu proses pembaca halaman. Dimulai saat pertama dipakai, diganti kalau macet."""

    def __init__(self, path, hdr):
        self.label = Path(path).name
        self.args = (str(path), hdr)
        self.proc = self.conn = None
        self.closed = False

    def start(self):
        if self.closed:
            raise Batal
        try:
            self.proc, self.conn = _siaga.pop()
        except IndexError:
            ctx = mp.get_context('spawn')
            self.conn, child = ctx.Pipe()
            proc = ctx.Process(target=_page_worker, args=(child,), daemon=True)
            proc.start()
            child.close()
            self.proc = proc
        self._kirim('buka', *self.args)

    def stop(self):
        if self.proc is None:
            return
        self.proc.terminate()
        self.proc.join(5)
        self.conn.close()
        self.proc = self.conn = None

    def release(self):
        """Selesai dengan PDF ini. Proses yang sehat disimpan untuk PDF berikutnya."""
        if self.proc is None:
            return
        try:
            self._kirim('buka', None, None)
            _siaga.append((self.proc, self.conn))
            self.proc = self.conn = None
        except (Batal, RuntimeError, OSError, EOFError):
            self.stop()

    def _kirim(self, *msg):
        self.conn.send(msg)
        batas = time.monotonic() + PAGE_TIMEOUT
        while not self.conn.poll(0.2 if PAGE_TIMEOUT else 0):
            if self.closed:
                raise Batal
            if time.monotonic() >= batas:
                self.stop()
                raise TimeoutError
        status, val = self.conn.recv()
        if status == 'err':
            raise RuntimeError(val)
        return val

    def call(self, *msg):
        if self.closed:
            raise Batal
        if self.proc is None:
            self.start()
        return self._kirim(*msg)

    def abort(self):
        """Hentikan dari thread lain; panggilan yang sedang menunggu langsung gagal."""
        self.closed = True
        proc = self.proc
        if proc is not None and proc.is_alive():
            proc.terminate()


def _words(text):
    return len(re.findall(r'\w+', text.replace('<br>', ' ')))


def _coba(runner, *msg):
    """Panggil pekerja. Hasil: (nilai, None) atau (None, alasan gagal)."""
    try:
        return runner.call(*msg), None
    except TimeoutError:        # prosesnya sudah dihentikan; panggilan berikutnya memulai yang baru
        return None, f'lebih dari {PAGE_TIMEOUT} dtk'
    except RuntimeError as e:
        return None, str(e)
    except (EOFError, OSError):
        runner.stop()
        return None, 'proses pekerja berhenti'


def page_md(runner, i):
    """Markdown satu halaman. Hasil diperiksa: kalau banyak kata di halaman tidak ikut
    (misalnya teks dianggap bagian gambar), coba mode berikutnya, terakhir teks polos."""
    plain, gagal = _coba(runner, 'teks', i)
    if gagal:
        log(f'[LAMBAT] {runner.label} hal. {i + 1}: teks polos tidak terbaca ({gagal})')
    need = _words(plain or '')
    for mode in range(len(MD_MODES)):
        md, reason = _coba(runner, 'md', i, mode)
        tag = 'LAMBAT'
        if reason is None:
            ratio = _words(IMG_RE.sub('', md)) / need if need >= TEXT_CHECK_MIN else 1.0
            if ratio >= TEXT_MIN_RATIO:
                return md
            reason, tag = f'hanya {ratio:.0%} teks tertangkap', 'TEKS'
        nxt = 'mencoba mode lain' if mode + 1 < len(MD_MODES) else 'memakai teks polos'
        log(f'[{tag}] {runner.label} hal. {i + 1}: {reason}; {nxt}')
    if plain is None:
        raise RuntimeError(f'halaman {i + 1} tidak bisa dibaca')
    return plain


def _area(r):
    return 0.0 if r.is_empty else r.get_area()


def repeated_xrefs(doc):
    """Gambar yang berulang di banyak halaman (logo, kop, latar) bukan konten."""
    n = doc.page_count
    if n < 3:
        return frozenset()
    cnt = {}
    for p in doc:
        try:
            for x in {im[0] for im in p.get_images(full=False)}:
                cnt[x] = cnt.get(x, 0) + 1
        except Exception:
            pass
    return frozenset(x for x, c in cnt.items() if c >= max(3, REPEAT_FRAC * n))


def raster_rects(page, repeated=frozenset()):
    pr = page.rect
    try:
        infos = page.get_image_info(xrefs=True)
    except TypeError:
        infos = page.get_image_info()
    except Exception:
        infos = []
    out = []
    for info in infos:
        if info.get('xref') in repeated:
            continue
        r = pymupdf.Rect(info['bbox']) & pr
        if _area(r) > 0:
            out.append(r)
    return out


def merge_rects(rects, gap=MERGE_GAP):
    rects = [pymupdf.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out = []
        for r in rects:
            for k, o in enumerate(out):
                grown = pymupdf.Rect(o.x0 - gap, o.y0 - gap, o.x1 + gap, o.y1 + gap)
                if grown.intersects(r):
                    out[k] = o | r
                    changed = True
                    break
            else:
                out.append(r)
        rects = out
    return rects


def figure_rects(page, raster):
    """Area figur pada halaman: gambar raster + grafik vektor yang bukan tabel/kotak teks.

    Latar seluas halaman dan dekorasi di kop/footer dibuang."""
    pr = page.rect
    page_area = _area(pr)
    top = pr.y0 + MARGIN_TOP * pr.height
    bottom = pr.y1 - MARGIN_BOTTOM * pr.height

    def decor(r):
        return _area(r) >= FIG_BG_AREA * page_area or r.y1 <= top or r.y0 >= bottom

    rects = [r for r in raster if not decor(r)]
    try:
        clusters = page.cluster_drawings()
    except Exception:
        clusters = []
    big = [pymupdf.Rect(c) & pr for c in clusters]
    big = [c for c in big if _area(c) >= VEC_MIN_AREA * page_area and not decor(c)]
    if big:
        try:
            tables = [pymupdf.Rect(t.bbox) for t in page.find_tables().tables]
        except Exception:
            tables = []
        for c in big:
            if any(_area(c & t) > 0.5 * _area(c) for t in tables):
                continue
            if len(page.get_text('words', clip=c)) > VEC_MAX_WORDS:
                continue
            rects.append(c)
    out = []
    for r in merge_rects(rects):
        if _area(r) < FIG_MIN_AREA * page_area:
            continue
        out.append(pymupdf.Rect(r.x0 - FIG_PAD, r.y0 - FIG_PAD,
                                r.x1 + FIG_PAD, r.y1 + FIG_PAD) & pr)
    return out


def plan_page(page, repeated=frozenset()):
    """Tentukan apa yang dirender dari satu halaman: daftar (rect, dpi).

    - Halaman yang punya teks (>= PAGE_TEXT_MIN karakter) SELALU dianggap halaman teks,
      termasuk scan yang sudah punya lapisan teks. Hanya figur di dalamnya yang diambil;
      latar, kop, footer, dan logo berulang diabaikan.
    - Halaman tanpa teks tapi berisi gambar/grafik (scan murni) dirender utuh lalu di-OCR."""
    pr = page.rect
    chars = len(''.join(page.get_text('text').split()))
    raster = raster_rects(page, repeated)
    figs = figure_rects(page, raster)
    if chars >= PAGE_TEXT_MIN:
        return [(r, FIG_DPI) for r in figs]
    return [(pr, OCR_PAGE_DPI)] if (raster or figs) else []


def _tunggu(future, bar):
    """Ambil hasil halaman sambil tetap memeriksa permintaan berhenti dari pengguna."""
    cek = getattr(bar, 'cek', None)
    while True:
        if cek:
            cek()
        try:
            return future.result(timeout=0.25)
        except FutureTimeout:
            if future.done():
                return future.result()


def convert_pdf(src, out, stem, bar, keep, ocr):
    files = []
    doc = pymupdf.open(str(src))
    if doc.needs_pass:
        doc.close()
        raise ValueError('PDF terkunci kata sandi. Buka kuncinya dulu, lalu coba lagi.')
    tmp = Path(tempfile.mkdtemp())
    runners, pool, selesai = [], None, False
    try:
        img_dir = tmp / 'img'
        img_dir.mkdir()
        try:
            hdr = pymupdf4llm.IdentifyHeaders(doc)
        except Exception:
            hdr = None
        total = doc.page_count
        bar.reset(total=total)
        repeated = repeated_xrefs(doc)
        n = jumlah_pekerja(total)
        runners = [PageRunner(src, hdr) for _ in range(n)]
        bebas = queue.SimpleQueue()
        for r in runners:
            bebas.put(r)

        def halaman(i):
            r = bebas.get()
            try:
                chunk = page_md(r, i).strip()
                imgs = []
                if keep or ocr:
                    imgs, gagal = _coba(r, 'gambar', i, repeated, str(img_dir))
                    if gagal:
                        log(f'[LAMBAT] {r.label} hal. {i + 1}: {gagal}; gambar dilewati')
                        imgs = []
                return chunk, imgs
            finally:
                bebas.put(r)

        # Halaman dibaca paralel, lalu di-OCR dan disusun berurutan. Gambar yang persis sama
        # (kop atau latar yang berulang) cukup di-OCR dan disimpan sekali.
        pool = ThreadPoolExecutor(n)
        futures = [pool.submit(halaman, i) for i in range(total)]
        chunks, texts, sama = [], {}, {}
        for fut in futures:
            chunk, imgs = _tunggu(fut, bar)
            links = []
            for name in imgs:
                f = img_dir / name
                digest = hashlib.sha256(f.read_bytes()).digest()
                if digest in sama:
                    f.unlink()
                    name = sama[digest]
                else:
                    sama[digest] = name
                    t = ocr_text(f) if ocr else ''
                    if t:
                        texts[name] = t
                    if not keep:
                        f.unlink()
                if keep or name in texts:
                    links.append(f'![]({name})')
            chunks.append('\n\n'.join(p for p in [chunk, *links] if p))
            bar.update(1)
        md = '\n\n'.join(c.strip() for c in chunks if c.strip())

        names = {}
        if keep:
            for i, f in enumerate(sorted(img_dir.iterdir()), 1):
                new = f'{stem}_img_{i:03d}{f.suffix}'
                shutil.copy(f, out / new)
                names[f.name] = new
                files.append(new)

        def sub(m):
            base = re.split(r'[\\/]', unquote(m.group(2)))[-1]
            block = quote_block(texts[base]) if base in texts else ''
            if base in names:
                link = f'![{m.group(1)}]({quote(names[base])})'
                return f'{link}\n\n{block}\n' if block else link
            if base in texts:
                return block
            return m.group(0)

        md = IMG_RE.sub(sub, md)
        md = clean_md(md) + '\n'
        selesai = True
    finally:
        if not selesai:
            for r in runners:
                r.abort()
        if pool:
            pool.shutdown(wait=True, cancel_futures=True)
        for r in runners:
            r.release() if selesai else r.stop()
        doc.close()
        shutil.rmtree(tmp, ignore_errors=True)
    return md, files


def convert_ipynb(src, out, stem, bar, keep, ocr):
    import nbformat     # hanya perlu untuk notebook; proses pembaca PDF tidak memuatnya

    nb = nbformat.read(str(src), as_version=4)
    lang = nb.metadata.get('language_info', {}).get('name', 'python')
    files = []

    def save(data, ext):
        if not keep:
            return None
        name = f'{stem}_img_{len(files) + 1:03d}.{ext}'
        (out / name).write_bytes(data)
        files.append(name)
        return quote(name)

    def img_md(alt, ref):
        return f'![{alt}]({ref})' if ref else ''

    def decode(mime, value):
        if isinstance(value, list):
            value = ''.join(value)
        return value.encode() if mime == 'image/svg+xml' else base64.b64decode(value)

    def md_cell(cell):
        text = ''.join(cell.source)
        text = DATA_URI_RE.sub(
            lambda m: img_md(m.group(1), save(base64.b64decode(m.group(3)), mime_ext(m.group(2)))), text)
        att = cell.get('attachments', {})

        def attach(m):
            data = att.get(m.group(2))
            if not data:
                return m.group(0)
            mime = next(iter(data))
            return img_md(m.group(1), save(decode(mime, data[mime]), mime_ext(mime.split('/', 1)[1])))

        return ATTACH_RE.sub(attach, text)

    parts = []
    bar.reset(total=len(nb.cells))
    for cell in nb.cells:
        if cell.cell_type == 'markdown':
            parts.append(md_cell(cell))
        elif cell.cell_type == 'raw':
            parts.append(fence(''.join(cell.source)))
        elif cell.cell_type == 'code':
            if ''.join(cell.source).strip():
                parts.append(fence(''.join(cell.source), lang))
            for o in cell.get('outputs', []):
                t = o.output_type
                if t == 'stream':
                    parts.append(fence(''.join(o.text)))
                elif t == 'error':
                    parts.append(fence(ANSI_RE.sub('', '\n'.join(o.traceback))))
                elif t in ('execute_result', 'display_data'):
                    imgs = [k for k in o.data if k.startswith('image/')]
                    for k in imgs:
                        ref = save(decode(k, o.data[k]), mime_ext(k.split('/', 1)[1]))
                        if ref:
                            parts.append(f'![]({ref})')
                    if not imgs:
                        if 'text/markdown' in o.data:
                            parts.append(''.join(o.data['text/markdown']))
                        elif 'text/plain' in o.data:
                            parts.append(fence(''.join(o.data['text/plain'])))
        bar.update(1)
    return '\n\n'.join(p for p in parts if p.strip()) + '\n', files


def _pasang(staging, target, baru, lama):
    """Pindahkan hasil jadi ke target, menggantikan file lama. Kalau gagal, file lama dikembalikan."""
    target.mkdir(parents=True, exist_ok=True)
    simpan = staging / '.lama'
    simpan.mkdir()
    dipindah, terpasang = [], []
    try:
        for nama in dict.fromkeys([*lama, *baru]):
            if (target / nama).is_file():
                _replace(target / nama, simpan / nama)
                dipindah.append(nama)
        for nama in baru:
            _replace(staging / nama, target / nama)
            terpasang.append(nama)
    except BaseException:
        for nama in terpasang:
            (target / nama).unlink(missing_ok=True)
        for nama in dipindah:
            _replace(simpan / nama, target / nama)
        raise


def buat_md(src, out, bar, keep, ocr):
    fn = convert_pdf if src.suffix.lower() == '.pdf' else convert_ipynb
    md, files = fn(src, out, src.stem, bar, keep, ocr)
    (out / f'{src.stem}.md').write_text(md, encoding='utf-8')
    return [f'{src.stem}.md'] + files


def process(src, target, bar, keep, ocr, lama=(), buat=buat_md):
    """Konversi ke folder sementara dulu. Hasil lama baru diganti setelah semuanya selesai."""
    HASIL.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.sementara-', dir=HASIL))
    try:
        files = buat(src, staging, bar, keep, ocr)
        _pasang(staging, target, files, lama)
        return files
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def convert_file(f, h, target_baru, bar, mode, baru=False, buat=buat_md, catatan=None):
    """Konversi satu file dan catat di index. target_baru() dipanggil hanya kalau perlu folder baru.
    h adalah kunci catatannya; website memakai kunci berbeda untuk tiap format tujuan (catatan = isi tambahan).

    Hasil: (status, folder hasil, daftar file)."""
    keep, ocr = MODES[mode]
    lama = load_index().get(h)
    if lama and not baru:
        status, target, files_lama = 'OVERWRITE', BASE / lama['dir'], lama['files']
    else:
        status, target, files_lama = 'BARU', target_baru(), ()
    try:
        files = process(f, target, bar, keep, ocr, files_lama, buat)
    except BaseException:
        if status == 'BARU':
            prune_empty(target)
        raise
    # index dibaca ulang: aplikasi dan terminal mungkin berjalan bersamaan
    idx = load_index()
    idx.pop(h, None)
    idx[h] = {'source': f.name, 'dir': str(target.relative_to(BASE)), 'files': files,
              'mode': mode, 'waktu': datetime.now().isoformat(timespec='seconds'), **(catatan or {})}
    save_index(idx)
    return status, target, files


def natkey(text):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', text)]


def list_files(d):
    return sorted((p for p in d.iterdir()
                   if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith('~')),
                  key=lambda p: p.name.lower())


def collect():
    """Kelompokkan input. Tiap subfolder di Input Baru = satu kelompok bernama sama dengan
    foldernya. Tanpa subfolder: semua file lepas satu kelompok tanpa nama folder.
    Jika ada subfolder, file lepas masuk kelompok "Chunk 1"."""
    subs = sorted((d for d in INPUT.iterdir() if d.is_dir() and not d.name.startswith('.')),
                  key=lambda d: natkey(d.name))
    work, used = [], set()
    for d in subs:
        files = list_files(d)
        if files:
            used.add(d.name.lower())
            work.append({'name': d.name, 'label': d.name, 'dir': d, 'files': files})

    loose = list_files(INPUT)
    if loose:
        if not work:
            # tanpa subfolder: hasil langsung di Hasil x, tanpa folder kelompok
            work.append({'name': '', 'label': 'Input Baru', 'dir': None, 'files': loose})
        else:
            name, k = 'Chunk 1', 2
            while name.lower() in used:
                name = f'Chunk 1 ({k})'
                k += 1
            work.insert(0, {'name': name, 'label': name + ' (file lepas)',
                            'dir': None, 'files': loose})
    return work


def ask(prompt, default=''):
    try:
        return input(prompt).strip()
    except EOFError:
        return default


def ask_modes(work, forced):
    ocr_ok = find_spec('rapidocr') is not None
    warned = False

    def fix(m):
        nonlocal warned
        if MODES[m][1] and not ocr_ok:
            if not warned:
                print('[PERINGATAN] Paket "rapidocr" belum terpasang, OCR dinonaktifkan. '
                      'Pasang: pip install rapidocr onnxruntime')
                warned = True
            return {3: 2, 4: 1}[m]
        return m

    if forced:
        return [fix(forced)] * len(work)

    print('\nMode konversi:')
    for k, v in MODE_LABELS.items():
        print(f'  {k}) {v}')
    print('  (OCR hanya berlaku untuk PDF)\n')

    modes = []
    for k, c in enumerate(work):
        while True:
            raw = ask(f'{c["label"]} ({len(c["files"])} file) [Enter = {DEFAULT_MODE}]: ')
            if not raw:
                m = DEFAULT_MODE
                break
            if len(raw) == 1 and raw in '1234':
                m = int(raw)
                break
            print('Pilih angka 1-4.')
        modes.append(fix(m))
        if k == 0 and len(work) > 1:
            if ask(f'Terapkan mode {m} ke {len(work) - 1} chunk lainnya? [y/N]: ').lower() in ('y', 'ya'):
                modes += [modes[0]] * (len(work) - 1)
                break
    return modes


def prune_empty(d):
    while d != BASE and not d.exists():
        d = d.parent
    while d != BASE and d.is_dir() and not any(d.iterdir()):
        d.rmdir()
        d = d.parent


def archive(f, name, stamp):
    dest = ARSIP / stamp / name
    dest.mkdir(parents=True, exist_ok=True)
    t, k = dest / f.name, 2
    while t.exists():
        t = dest / f'{f.stem} ({k}){f.suffix}'
        k += 1
    shutil.move(str(f), str(t))


TUTORIAL = '''
============================================================
 SELAMAT DATANG di PDF IPYNB to MD
============================================================
Ini pertama kali skrip dijalankan. Folder berikut sudah dibuat:

  {base}
    Input Baru

CARA KERJA
1. Taruh file .pdf / .ipynb langsung di "Input Baru".
   - Tanpa subfolder: semua file dianggap satu kelompok dan hasilnya
     langsung di "Hasil\\Hasil x" (tanpa folder kelompok).
   - Butuh pengaturan berbeda untuk sebagian file? Buat subfolder
     dengan nama bebas di "Input Baru" (mis. "Laporan", "Materi Kuliah")
     dan taruh filenya di sana. Hasilnya memakai nama subfolder itu.
2. Jalankan skrip lagi. Kamu akan ditanya mode untuk tiap kelompok:
     1) Markdown saja
     2) Markdown + gambar terpisah
     3) Markdown + gambar terpisah + teks OCR   (default)
     4) Markdown + teks OCR, gambar tidak disimpan
   OCR hanya untuk PDF. Lewati pertanyaan dengan: --mode 1..4
   File yang isinya sama dengan yang pernah diproses menimpa hasil lama;
   pakai --baru supaya selalu dibuatkan folder Hasil baru.
3. Hasil ada di "Hasil\\Hasil 1", "Hasil\\Hasil 2", dan seterusnya, di
   dalam folder kelompoknya. Kelompok dengan banyak file dibuatkan subfolder
   bernama file lengkap dengan ekstensi. File identik (hash sama) menimpa
   hasil lama di folder yang sama.
4. Setelah selesai, file dipindah ke "Arsip Input\\<waktu run>\\<nama kelompok>".
   Subfolder yang sudah kosong dihapus. File yang gagal tetap di tempatnya.

PAKET YANG DIBUTUHKAN
  pip install pymupdf4llm nbformat tqdm rapidocr onnxruntime

SEKARANG: taruh file di "Input Baru", lalu jalankan ulang:
  python pdf_ipynb_to_md.py
'''


def first_run():
    BASE.mkdir(parents=True, exist_ok=True)
    INPUT.mkdir(parents=True, exist_ok=True)
    print(TUTORIAL.format(base=BASE))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', type=int, choices=[1, 2, 3, 4],
                    help='terapkan satu mode ke semua chunk tanpa bertanya')
    ap.add_argument('--baru', action='store_true',
                    help='selalu buat folder Hasil baru, walau isi file sudah pernah diproses (tidak menimpa)')
    args = ap.parse_args()

    if not INPUT.is_dir():
        first_run()
        return

    migrate_hasil()
    repair_index()
    work = collect()
    if not work:
        print('Input Baru kosong. Taruh file .pdf/.ipynb langsung di "Input Baru" '
              '(atau di subfolder bernama bebas untuk mengelompokkan), lalu jalankan ulang.')
        return

    print('Terdeteksi:')
    for c in work:
        print(f'  {c["label"]}: {len(c["files"])} file')

    modes = ask_modes(work, args.mode)
    new_dir = None

    def folder_baru():
        nonlocal new_dir
        if new_dir is None:
            new_dir = next_hasil_dir()
            new_dir.mkdir(parents=True)
        return new_dir

    seen, done, deferred = {}, [], []
    saved = {}  # folder Hasil n -> {'BARU': jumlah, 'OVERWRITE': jumlah}

    total_bar = tqdm(total=sum(len(c['files']) for c in work), desc='Total    ',
                     unit='file', position=0, dynamic_ncols=True)
    doc_bar = tqdm(total=1, desc='Dokumen  ', unit='unit',
                   position=1, leave=False, dynamic_ncols=True)

    for c, mode in zip(work, modes):
        multi = len(c['files']) > 1
        tqdm.write(f'\n== {c["label"]} | mode {mode}: {MODE_LABELS[mode]} ==')

        for f in c['files']:
            doc_bar.set_description(f'{f.name[:28]:<28}')
            doc_bar.reset(total=1)
            h = sha256(f)
            if h in seen:
                deferred.append((f, c['name'], h))
                total_bar.update(1)
                continue
            seen[h] = False

            try:
                status, target, out_files = convert_file(
                    f, h, lambda: folder_baru() / c['name'] / (f.name if multi else ''),
                    doc_bar, mode, args.baru)
                seen[h] = True
                done.append((f, c['name']))
                cnt = saved.setdefault(hasil_root(target), {})
                cnt[status] = cnt.get(status, 0) + 1
                tqdm.write(f'[{status}] {f.name} -> {target.relative_to(BASE)} ({len(out_files)} file)')
            except Exception as e:
                tqdm.write(f'[GAGAL] {f.name}: {type(e).__name__}: {e}')
            total_bar.update(1)

    doc_bar.close()
    total_bar.close()
    lepas_pekerja()

    if saved:
        print('\nHasil disimpan di:')
        for root, cnt in sorted(saved.items(), key=lambda kv: natkey(kv[0].name)):
            parts = []
            if cnt.get('BARU'):
                parts.append(f"{cnt['BARU']} file baru")
            if cnt.get('OVERWRITE'):
                parts.append(f"{cnt['OVERWRITE']} file menimpa hasil lama (hash sama)")
            print(f'  {root.relative_to(BASE)}  ->  ' + ', '.join(parts))
            print(f'    {root}')
        print()

    for f, name, h in deferred:
        if seen[h]:
            print(f'[SKIP] {f.name}: isi sama dengan file lain di run ini')
            done.append((f, name))
        else:
            print(f'[TUNDA] {f.name}: file identiknya gagal diproses, tetap di Input Baru')

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    for f, name in done:
        archive(f, name, stamp)
    for c in work:
        d = c['dir']
        if d and d.is_dir() and not any(d.iterdir()):
            d.rmdir()

    failed = len(seen) - sum(seen.values()) + sum(1 for _, _, h in deferred if not seen[h])
    if failed:
        print(f'{failed} file gagal/tertunda dan masih ada di Input Baru.')
    print('Selesai. Taruh file berikutnya di "Input Baru", lalu jalankan ulang.')


if __name__ == '__main__':
    mp.freeze_support()
    main()
