"""Uji perilaku mesin konversi. Semua berjalan di folder sementara, bukan di folder hasil asli."""
import json
import sys
import threading
import time
from pathlib import Path

import nbformat
import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pdf_ipynb_to_md as m


class Bar:
    def __init__(self, batal=None):
        self.n, self.total, self.batal = 0, 0, batal

    def reset(self, total=0):
        self.n, self.total = 0, total

    def update(self, n):
        self.n += n

    def cek(self):
        if self.batal and self.batal.is_set():
            raise m.Batal


@pytest.fixture
def base(tmp_path):
    lama = m.BASE
    m.set_base(tmp_path)
    yield tmp_path
    m.set_base(lama)


def pdf(path, halaman=3, gambar=False, sandi=None):
    d = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 200))
    pix.set_rect(pix.irect, (200, 30, 30))
    for i in range(halaman):
        p = d.new_page()
        for k in range(12):
            p.insert_text((72, 300 + 20 * k), f'Halaman {i + 1} baris {k + 1} berisi kalimat contoh untuk diuji')
        if gambar:
            p.insert_image(pymupdf.Rect(100, 110, 400, 270), pixmap=pix)
    kw = {'encryption': pymupdf.PDF_ENCRYPT_AES_256, 'user_pw': sandi, 'owner_pw': sandi} if sandi else {}
    d.save(str(path), **kw)
    return path


def konversi(f, target, bar=None, mode=1, **kw):
    return m.convert_file(f, m.sha256(f), lambda: target, bar or Bar(), mode, **kw)


def test_urutan_halaman_dan_progres(base):
    f, bar = pdf(base / 'a.pdf', 30), Bar()
    _, target, files = konversi(f, base / 'Hasil/Hasil 1', bar)
    md = (target / 'a.md').read_text(encoding='utf-8')
    pos = [md.index(f'Halaman {i} baris 1 ') for i in range(1, 31)]
    assert pos == sorted(pos)
    assert (bar.n, bar.total, files) == (30, 30, ['a.md'])
    assert not list((base / 'Hasil').glob('.sementara-*'))


def test_gambar_sama_disimpan_sekali(base):
    f = pdf(base / 'a.pdf', 2, gambar=True)
    _, target, files = konversi(f, base / 'Hasil/Hasil 1', mode=2)
    assert files == ['a.md', 'a_img_001.png']
    assert (target / 'a.md').read_text(encoding='utf-8').count('(a_img_001.png)') == 2


def test_gagal_tidak_menghapus_hasil_lama(base, monkeypatch):
    f = pdf(base / 'a.pdf')
    _, target, _ = konversi(f, base / 'Hasil/Hasil 1')
    isi, index = (target / 'a.md').read_bytes(), m.INDEX.read_bytes()

    def rusak(*a):
        raise RuntimeError('contoh gagal')
    monkeypatch.setattr(m, 'convert_pdf', rusak)
    with pytest.raises(RuntimeError):
        konversi(f, base / 'Hasil/Hasil 2')
    assert (target / 'a.md').read_bytes() == isi
    assert m.INDEX.read_bytes() == index


def test_pemasangan_gagal_dikembalikan(base, monkeypatch):
    f = pdf(base / 'a.pdf', 2, gambar=True)
    _, target, files = konversi(f, base / 'Hasil/Hasil 1', mode=2)
    assert len(files) == 2
    sebelum = {n: (target / n).read_bytes() for n in files}
    asli = m._replace

    def macet(src, dst):
        if '.sementara-' in str(src) and '.lama' not in str(src) and Path(dst).suffix == '.png':
            raise PermissionError('terkunci')
        asli(src, dst)
    monkeypatch.setattr(m, '_replace', macet)
    with pytest.raises(PermissionError):
        konversi(f, base / 'x', mode=2)
    assert {n: (target / n).read_bytes() for n in files} == sebelum


def test_overwrite_dan_baru(base):
    f = pdf(base / 'a.pdf', 2, gambar=True)
    konversi(f, base / 'Hasil/Hasil 1', mode=2)
    st, target, files = konversi(f, base / 'Hasil/Hasil 2', mode=1)
    assert (st, target.name, files) == ('OVERWRITE', 'Hasil 1', ['a.md'])
    assert [p.name for p in target.iterdir()] == ['a.md']
    st, target, _ = konversi(f, base / 'Hasil/Hasil 2', baru=True)
    assert (st, target.name) == ('BARU', 'Hasil 2')
    assert (base / 'Hasil/Hasil 1/a.md').exists()


def test_pdf_terkunci(base):
    f = pdf(base / 'a.pdf', sandi='contoh')
    with pytest.raises(ValueError, match='kata sandi'):
        konversi(f, base / 'Hasil/Hasil 1')
    assert not m.INDEX.exists()


@pytest.mark.parametrize('halaman_ke', [0, 5])     # 0 = saat proses pembaca baru dimulai
def test_batal_cepat_dan_bersih(base, halaman_ke):
    m.lepas_pekerja()
    f, stop = pdf(base / 'a.pdf', 200), threading.Event()
    waktu = []

    class BarBatal(Bar):
        def update(self, n):
            super().update(n)
            if self.n == halaman_ke:
                self.minta()

        def reset(self, total=0):
            super().reset(total)
            if halaman_ke == 0:
                threading.Timer(0.05, self.minta).start()

        def minta(self):
            waktu.append(time.time())
            stop.set()
    with pytest.raises(m.Batal):
        konversi(f, base / 'Hasil/Hasil 1', BarBatal(stop))
    assert time.time() - waktu[0] < 6
    assert not m.INDEX.exists()
    assert not (base / 'Hasil').exists() or not list((base / 'Hasil').iterdir())


def test_halaman_macet_diganti_teks_polos(base, monkeypatch):
    monkeypatch.setattr(m, 'PAGE_TIMEOUT', 0)
    pesan = []
    monkeypatch.setattr(m, 'log', pesan.append)
    with pytest.raises(RuntimeError, match='tidak bisa dibaca'):
        konversi(pdf(base / 'a.pdf', 1), base / 'Hasil/Hasil 1')
    assert any('LAMBAT' in p for p in pesan)


def test_perbaikan_index(base):
    d = base / 'Hasil/Hasil 2/Chunk 1/a.pdf'
    d.mkdir(parents=True)
    (d / 'a.md').write_text('x')
    lain = base / 'Hasil/Hasil 3/a.pdf'
    lain.mkdir(parents=True)
    (lain / 'a.md').write_text('y')
    m.save_index({'h1': {'source': 'a.pdf', 'dir': 'Hasil 2\\a.pdf', 'files': ['a.md']},
                  'h2': {'source': 'b.pdf', 'dir': 'Hasil 2\\b.pdf', 'files': ['b.md']}})
    assert m.repair_index() == 1
    idx = json.loads(m.INDEX.read_text(encoding='utf-8'))
    assert base / idx['h1']['dir'] == d
    assert idx['h2']['dir'] == 'Hasil 2\\b.pdf'
    assert len(list(base.glob('index.cadangan-*.json'))) == 1
    assert m.repair_index() == 0


def test_index_rusak_disisihkan(base):
    m.INDEX.write_text('{rusak')
    assert m.load_index() == {}
    assert len(list(base.glob('index.rusak-*.json'))) == 1


def test_notebook(base):
    nb = nbformat.v4.new_notebook()
    nb.cells = [nbformat.v4.new_markdown_cell('# Judul'), nbformat.v4.new_code_cell('print(1)')]
    f = base / 'n.ipynb'
    nbformat.write(nb, str(f))
    _, target, _ = konversi(f, base / 'Hasil/Hasil 1')
    assert '# Judul' in (target / 'n.md').read_text(encoding='utf-8')


def test_proses_dipakai_ulang_antar_pdf(base):
    m.lepas_pekerja()
    konversi(pdf(base / 'a.pdf', 1), base / 'Hasil/Hasil 1')
    pid = [p.pid for p, _ in m._siaga]
    _, target, _ = konversi(pdf(base / 'b.pdf', 2), base / 'Hasil/Hasil 2')
    assert len(pid) == 1 and [p.pid for p, _ in m._siaga] == pid
    assert 'Halaman 2 baris 1 ' in (target / 'b.md').read_text(encoding='utf-8')
    m.lepas_pekerja()
    assert not m._siaga


def test_jumlah_pekerja_mengikuti_ram(monkeypatch):
    monkeypatch.setattr(m, 'MAX_WORKERS', 6)
    monkeypatch.setattr(m, '_siaga', [])
    for ram, halaman, harap in [(100, 100, 1), (800, 100, 2), (9000, 100, 6), (9000, 10, 2), (None, 100, 6)]:
        monkeypatch.setattr(m, '_ram_bebas_mb', lambda: ram)
        assert m.jumlah_pekerja(halaman) == harap


def test_judul_tanpa_sisa_tanda_tebal():
    assert m.clean_md('## **FILOSOFI TATA TERTIB** **KULIAH KERJA**') == '## FILOSOFI TATA TERTIB KULIAH KERJA'
    assert m.clean_md('Teks **tebal** biasa') == 'Teks **tebal** biasa'
