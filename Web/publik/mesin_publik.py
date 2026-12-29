"""Menjalankan pdf_ipynb_to_md.py dan dokumen.py di dalam browser (Pyodide).

Di browser tidak ada proses atau thread tambahan, Pandoc dipanggil sebagai fungsi, dan PDF dibuat oleh Typst."""
import json
import re
import sys
import tempfile
import types
from pathlib import Path

import jembatan
from pyodide.ffi import to_js


def _tiruan(nama, **isi):
    m = types.ModuleType(nama)
    m.__dict__.update(isi)
    sys.modules[nama] = m
    return m


class _Sel(dict):
    __getattr__ = dict.__getitem__


def _baca_notebook(path, as_version=4):
    nb = json.loads(Path(path).read_text(encoding='utf-8'), object_hook=_Sel)
    if not isinstance(nb, dict) or nb.get('nbformat') != 4 or 'cells' not in nb:
        raise ValueError('Notebook ini rusak atau versinya terlalu lama. Simpan ulang di Jupyter, lalu coba lagi.')
    nb.setdefault('metadata', _Sel())
    return nb


_tiruan('nbformat', read=_baca_notebook)
# PyMuPDF baru dimuat kalau ada PDF. Mesinnya mengimpor nama ini sejak awal, jadi disediakan wadahnya.
_PDF = ('pymupdf', 'pymupdf4llm', 'tqdm')


_tiruan('fire', Fire=None)          # hanya untuk baris perintah pdf2docx


def _tata_pdf(src, tujuan, kerja, bar):
    """PDF -> DOCX langsung di sini, tanpa proses terpisah."""
    import pymupdf
    sys.modules.setdefault('fitz', pymupdf)
    import tata_pdf
    lalu = None

    def maju(n, total):
        nonlocal lalu
        if lalu is None:
            bar.reset(total)
        bar.update(n - (lalu or 0))
        lalu = n
    try:
        tata_pdf.ubah(str(src), str(tujuan), maju)
    except ValueError:
        raise
    except tata_pdf.TidakCocok:
        return False
    except Exception as e:
        print(f'{type(e).__name__}: {e}')
        return False
    return tujuan.is_file()


def _muat():
    ada = True
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        ada = False
        for n in _PDF:
            _tiruan(n, tqdm=None)
    for n in ('dokumen', 'pdf_ipynb_to_md'):
        sys.modules.pop(n, None)
    import pdf_ipynb_to_md as mesin
    import dokumen
    if not ada:
        for n in _PDF:
            sys.modules.pop(n)
    mesin.PageRunner, mesin.ThreadPoolExecutor, mesin.jumlah_pekerja = Pembaca, Berurutan, lambda n: 1
    mesin.log = _catat
    dokumen._pandoc, dokumen._buat_pdf, dokumen._tata_pdf, dokumen.PENYUSUN_PDF = _pandoc, _buat_pdf, _tata_pdf, 'typst'
    return mesin, dokumen, ada


class Pembaca:
    """Pengganti PageRunner: halaman dibaca langsung, tanpa proses terpisah."""

    def __init__(self, path, hdr):
        import pymupdf
        self.label, self.hdr, self.doc = Path(path).name, hdr, pymupdf.open(str(path))

    def call(self, job, *args):
        try:
            if job == 'md':
                return MESIN._md_job(self.doc, self.hdr, *args)
            if job == 'teks':
                return self.doc[args[0]].get_text('text', sort=True)
            return MESIN._render_job(self.doc, *args)
        except Exception as e:
            raise RuntimeError(f'{type(e).__name__}: {e}') from None

    def stop(self):
        self.doc.close()

    release = abort = stop


class _Nanti:
    def __init__(self, fn, args):
        self.fn, self.args = fn, args

    def result(self, timeout=None):
        return self.fn(*self.args)

    def done(self):
        return True


class Berurutan:
    """Pengganti ThreadPoolExecutor: tiap halaman dikerjakan saat hasilnya diminta."""

    def __init__(self, *_):
        pass

    def submit(self, fn, *args):
        return _Nanti(fn, args)

    def shutdown(self, **_):
        pass


PERIKSA = []


def _catat(pesan):
    print(pesan)
    if pesan.endswith(('memakai teks polos', 'gambar dilewati')) and (m := re.search(r'hal\. (\d+)', pesan)):
        PERIKSA.append(int(m[1]))


class Kemajuan:
    n = total = 0

    def reset(self, total=0):
        self.n, self.total = 0, total
        jembatan.maju(0, total)

    def update(self, n):
        self.n += n
        jembatan.maju(self.n, self.total)

    def cek(self):
        pass


def _pandoc(cek, cwd, *args):
    """Terjemahkan argumen baris perintah yang dipakai dokumen.py menjadi pilihan pandoc.wasm."""
    cwd, opsi, meta, file = Path(cwd), {}, {}, {}
    sisa = [str(a) for a in args]

    def titip(path, nama=None):
        p = cwd / path
        file[nama or p.name] = p.read_bytes()
        return nama or p.name

    masuk, keluar = None, None
    while sisa:
        a = sisa.pop(0)
        if a in ('--sandbox', '--mathml', '--embed-resources'):     # tidak ada jaringan, dan MathML sudah bawaan
            if a == '--embed-resources':
                opsi['embed-resources'] = True
        elif a in ('-f', '-t'):
            opsi['from' if a == '-f' else 'to'] = sisa.pop(0)
        elif a == '-o':
            keluar = cwd / sisa.pop(0)
        elif a in ('-M', '--metadata'):
            k, v = sisa.pop(0).split('=', 1)
            meta[k] = v
        elif a == '-c':
            opsi['css'] = [titip(sisa.pop(0))]
        elif a == '--reference-doc':
            opsi['reference-doc'] = titip(sisa.pop(0))
        elif a == '--standalone':
            opsi['standalone'] = True
        elif a.startswith('--'):
            k, v = a[2:].split('=', 1)
            opsi[k] = v
        else:
            masuk = titip(a, 'masuk' + Path(a).suffix)
    opsi['input-files'] = [masuk]
    if meta:
        opsi['metadata'] = meta
    if keluar:
        opsi['output-file'] = 'keluar' + keluar.suffix
        for p in cwd.iterdir():
            if p.is_file() and not p.name.startswith('.'):
                titip(p.name)
    stdout, stderr, hasil = jembatan.pandoc(json.dumps(opsi), to_js(list(file.items())))
    if stderr:
        print(stderr)
    ada = {n: b.to_bytes() for n, b in hasil}
    stdout = stdout.to_bytes()
    if keluar:
        isi = ada.pop(opsi['output-file'], b'')
        if not isi and 'ERROR' in stderr or not isi and opsi.get('to') not in ('plain',) and not opsi['to'].startswith('gfm'):
            raise ValueError('File rusak, terkunci, atau isinya bukan format yang sesuai dengan ekstensinya.')
        keluar.write_bytes(isi)
    elif not stdout:
        if not (cwd / args[-1]).read_bytes().strip():
            return b''
        raise ValueError('File rusak, terkunci, atau isinya bukan format yang sesuai dengan ekstensinya.')
    for n, b in ada.items():
        (cwd / n).parent.mkdir(parents=True, exist_ok=True)
        (cwd / n).write_bytes(b)
    return stdout


GAYA_PDF = '''#set page(paper: "a4", margin: (x: 20mm, y: 20mm))
#set text(size: 11pt, lang: "id")
#set par(leading: 0.65em, spacing: 1.1em)
#show heading: set block(above: 1.5em, below: 0.8em)
#set table(stroke: 0.5pt + luma(140), inset: 6pt)
#show table: set align(left)
#show figure: set block(breakable: true)
#show figure.where(kind: table): set align(left)
#show raw.where(block: true): it => block(width: 100%, inset: 8pt, fill: luma(245), stroke: 0.5pt + luma(220), it)
#show link: set text(fill: rgb("#1B56C4"))
#show image: it => layout(ruang => { let u = measure(it); if u.width > ruang.width { block(width: 100%, scale(ruang.width / u.width * 100%, reflow: true, it)) } else { it } })
#let horizontalrule = line(length: 100%, stroke: 0.5pt + luma(160))

'''


def _buat_pdf(d, tulis, tempat, stem, hasil, kerja, cek, g=None):
    tulis(d, tempat / 'cetak.typ', '-t', 'typst')
    import gaya
    sumber = GAYA_PDF + (gaya.awalan_typst(g) if g else '') + (tempat / 'cetak.typ').read_text(encoding='utf-8')
    gambar = [(p.name, p.read_bytes()) for p in tempat.iterdir() if '_img_' in p.name]
    try:
        hasil.write_bytes(jembatan.typst(sumber, to_js(gambar)).to_bytes())
    except Exception as e:
        print(e)
        raise ValueError('PDF tidak berhasil dibuat. Coba format lain, misalnya Word.') from None


MESIN = DOKUMEN = None
ADA_PDF = False


def ubah(nama, isi, ke, gambar):
    global MESIN, DOKUMEN, ADA_PDF
    if MESIN is None or nama.lower().endswith('.pdf') and not ADA_PDF:
        MESIN, DOKUMEN, ADA_PDF = _muat()
    PERIKSA.clear()
    with tempfile.TemporaryDirectory() as t:
        src, keluar, teks = Path(t) / nama, Path(t) / 'keluar', Path(t) / 'teks' / 'isi.md'
        src.write_bytes(isi.tobytes() if hasattr(isi, 'tobytes') else bytes(isi))
        keluar.mkdir()
        files = DOKUMEN.buat(ke, teks)(src, keluar, Kemajuan(), gambar, False)
        baca = keluar / files[0] if ke == 'md' else teks
        return to_js([[(n, (keluar / n).read_bytes()) for n in files], baca.read_text(encoding='utf-8'), sorted(set(PERIKSA))])
