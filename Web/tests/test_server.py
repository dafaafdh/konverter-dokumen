"""Tes server web: unggah, konversi, unduh, dan penolakan permintaan asing. Memakai folder data sementara."""
import http.client
import io
import json
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

import nbformat
import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server as s


def pdf(teks, halaman=1, sandi=None):
    d = pymupdf.open()
    for i in range(halaman):
        d.new_page().insert_text((72, 100), f'{teks} halaman {i + 1}', fontsize=14)
    return d.tobytes(**({'encryption': pymupdf.PDF_ENCRYPT_AES_256, 'user_pw': sandi, 'owner_pw': sandi} if sandi else {}))


def notebook(teks):
    return nbformat.writes(nbformat.v4.new_notebook(cells=[nbformat.v4.new_markdown_cell(teks)])).encode()


class Klien:
    def __init__(self, port):
        self.port = port

    def minta(self, cara, jalur, isi=None, **kepala):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        c.request(cara, jalur, isi, {'X-Aplikasi': s.NAMA, **{k.replace('_', '-'): v for k, v in kepala.items()}})
        r = c.getresponse()
        b = r.read()
        c.close()
        return r, b

    def json(self, cara, jalur, isi=None):
        r, b = self.minta(cara, jalur, json.dumps(isi) if isi is not None else None)
        return r.status, json.loads(b)

    def unggah(self, jalur, isi):
        r, b = self.minta('POST', '/api/unggah?jalur=' + quote(jalur, safe=''), isi)
        return r.status, json.loads(b)

    def tunggu(self, batas=60):
        akhir = time.time() + batas
        while time.time() < akhir:
            k = self.json('GET', '/api/keadaan')[1]
            if not k['jalan']:
                return k['items']
            time.sleep(0.1)
        raise TimeoutError

    def konversi(self, **opsi):
        self.json('POST', '/api/mulai', {'gambar': True, 'ocr': False, 'baru': False, **opsi})
        return self.tunggu()


@pytest.fixture
def klien(tmp_path, monkeypatch):
    lama = s.mesin.BASE
    s.mesin.set_base(tmp_path)
    monkeypatch.setattr(s, 'UNGGAHAN', tmp_path / 'unggahan')
    monkeypatch.setattr(s, 'PRATINJAU', tmp_path / 'pratinjau')
    s.Tangan.antrean = s.Antrean()
    server = s.Server(('127.0.0.1', 0), s.Tangan)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Klien(server.server_address[1])
    server.shutdown()
    server.server_close()
    s.mesin.set_base(lama)


def test_folder_bertingkat_sampai_zip(klien, tmp_path):
    klien.unggah('Kuliah/Minggu 1/materi.pdf', pdf('Regresi'))
    klien.unggah('Kuliah/Minggu 2/materi.pdf', pdf('Klaster'))
    klien.unggah('Kuliah/catatan.ipynb', notebook('# Catatan'))
    items = klien.konversi()
    assert [i['status'] for i in items] == ['selesai'] * 3
    assert (tmp_path / 'Hasil/Hasil 1/Kuliah/Minggu 1/materi.pdf/materi.md').is_file()
    assert (tmp_path / 'Hasil/Hasil 1/Kuliah/Minggu 2/materi.pdf/materi.md').is_file()
    r, b = klien.minta('POST', '/api/unduh', json.dumps({'ids': [i['id'] for i in items]}))
    z = zipfile.ZipFile(io.BytesIO(b))
    assert 'Kuliah.zip' in r.getheader('Content-Disposition')
    assert sorted(z.namelist()) == ['Kuliah/Minggu 1/materi.pdf/materi.md', 'Kuliah/Minggu 2/materi.pdf/materi.md',
                                    'Kuliah/catatan.ipynb/catatan.md']
    assert 'Klaster' in z.read('Kuliah/Minggu 2/materi.pdf/materi.md').decode()
    assert not list((tmp_path / 'unggahan').iterdir())      # salinan sementara dibersihkan


def test_nama_sama_tidak_saling_menimpa(klien, tmp_path):
    klien.unggah('a.pdf', pdf('Satu'))
    klien.unggah('a.pdf', pdf('Dua'))
    klien.konversi()
    assert sorted(p.name for p in (tmp_path / 'Hasil/Hasil 1').iterdir()) == ['a (2).pdf', 'a.pdf']


def test_satu_markdown_diunduh_langsung(klien):
    klien.unggah('a.ipynb', notebook('# Halo'))
    h = klien.konversi()[0]['hash']
    r, b = klien.minta('POST', '/api/unduh', json.dumps({'hashes': [h]}))
    assert 'a.md' in r.getheader('Content-Disposition') and b.startswith(b'# Halo')
    assert klien.json('GET', f'/api/hasil/{h}')[1]['teks'].startswith('# Halo')
    assert klien.json('GET', '/api/riwayat')[1][0]['nama'] == 'a.ipynb'


def test_gagal_tidak_menghentikan_yang_lain(klien):
    klien.unggah('rusak.pdf', b'bukan pdf')
    klien.unggah('kunci.pdf', pdf('x', sandi='y'))
    klien.unggah('baik.pdf', pdf('Baik'))
    assert [i['status'] for i in klien.konversi()] == ['gagal', 'gagal', 'selesai']
    items = klien.konversi(ulangi=[1])
    assert items[0]['status'] == 'gagal' and items[0]['pesan']


def test_jalur_berbahaya_dan_format_lain_ditolak(klien, tmp_path):
    assert klien.unggah('x.exe', b'MZ')[0] == 400
    assert klien.unggah('kosong.pdf', b'')[0] == 400
    klien.unggah('../../..\\C:\\luar.pdf', pdf('Luar'))
    klien.konversi()
    semua = [p for p in tmp_path.rglob('luar.md')]
    assert len(semua) == 1 and not list(tmp_path.parent.glob('*.md'))
    assert s.urai_jalur('a/con.pdf') == (['a'], '_con.pdf')
    assert len(s.urai_jalur('x' * 300 + '.pdf')[1]) == 80


def test_halaman_web_lain_ditolak(klien, tmp_path):
    c = http.client.HTTPConnection('127.0.0.1', klien.port)
    c.request('POST', '/api/mulai', '{}', {'Content-Type': 'text/plain'})
    assert c.getresponse().status == 403                    # tanpa kepala khusus
    assert klien.minta('GET', '/api/keadaan', Host='jahat.example')[0].status == 403
    (tmp_path / 'rahasia.txt').write_text('x')
    for j in ('/../server.py', '/..%2Fserver.py', '/api/gambar/abc/..%2F..%2Frahasia.txt'):
        assert klien.minta('GET', j)[0].status in (400, 404)


def test_hentikan_lalu_lanjut(klien, tmp_path):
    klien.unggah('panjang.pdf', pdf('Isi', 40))
    klien.json('POST', '/api/mulai', {'gambar': True, 'ocr': False, 'baru': False})
    klien.json('POST', '/api/berhenti', {})
    assert klien.tunggu()[0]['status'] == 'menunggu'
    assert not list(tmp_path.rglob('*.md'))
    assert klien.konversi()[0]['status'] == 'selesai'


def test_hapus_membuang_salinan(klien, tmp_path):
    i = klien.unggah('a.pdf', pdf('A'))[1]['id']
    assert klien.json('POST', '/api/hapus', {'ids': [i]})[1]['items'] == []
    assert not list((tmp_path / 'unggahan').iterdir())


GAMBAR = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJ'
          'RU5ErkJggg==')
MD = f"""# Judul Uji

Kalimat **tebal** é dengan rumus $x^2$.

| Nama | Nilai |
|------|-------|
| Ani<br>Budi | 90 |

![titik]({GAMBAR}) ![jauh](http://127.0.0.1:9/a.png) ![luar](../../../rahasia.png)
"""


@pytest.mark.parametrize('ke', [f for f in s.dokumen.KELUAR if f != 'md'])
def test_markdown_ke_format_lain_dan_kembali(klien, tmp_path, ke):
    klien.unggah('uji.md', MD.encode())
    i = klien.konversi(ke=ke)[0]
    assert i['status'] == 'selesai', i['pesan']
    f, = [p for p in (tmp_path / 'Hasil').rglob('*') if p.is_file()]
    assert f.name == f'uji.{ke}' and f.stat().st_size
    teks = klien.json('GET', f"/api/hasil/{i['hash']}")[1]['teks']
    assert '# Judul Uji' in teks and '90' in teks and '$x^2$' in teks
    assert klien.json('GET', '/api/riwayat')[1][0]['format'] == ke
    r, b = klien.minta('POST', '/api/unduh', json.dumps({'hashes': [i['hash']]}))
    assert f'uji.{ke}' in r.getheader('Content-Disposition') and b == f.read_bytes()
    # hasilnya bisa dibaca lagi, lengkap dengan gambar (kecuali teks polos)
    klien.unggah(f'balik.{ke}', b)
    j = klien.konversi(ke='md')[1]
    assert j['status'] == 'selesai', j['pesan']
    md = klien.json('GET', f"/api/hasil/{j['hash']}")[1]['teks']
    for kata in ('Judul Uji', 'tebal', 'é', 'Budi', '90', *([] if ke == 'txt' else ['jauh'])):
        assert kata in md, md
    if ke not in ('txt', 'pdf', 'rtf'):
        assert 'balik_img_001.png' in md
        assert klien.minta('GET', f"/api/gambar/{j['hash']}/balik_img_001.png")[0].status == 200


def test_pdf_dan_notebook_ke_word(klien, tmp_path):
    klien.unggah('a.pdf', pdf('Regresi', 2))
    klien.unggah('b.ipynb', notebook('# Catatan'))
    klien.unggah('c.txt', 'baris satu\nbaris *dua*\n\nparagraf'.encode('utf-16'))
    klien.unggah('d.docx', b'bukan docx')
    items = klien.konversi(ke='docx')
    assert [i['status'] for i in items] == ['selesai', 'selesai', 'selesai', 'gagal']
    assert 'Regresi halaman 2' in klien.json('GET', f"/api/hasil/{items[0]['hash']}")[1]['teks']
    assert 'baris \\*dua\\*' in klien.json('GET', f"/api/hasil/{items[2]['hash']}")[1]['teks']


def test_format_tujuan_tidak_saling_menimpa(klien, tmp_path):
    for ke in ('md', 'html', 'pdf'):
        klien.unggah('a.pdf', pdf('Sama'))
        items = klien.konversi(ke=ke)
    assert items[-1]['status'] == 'gagal' and 'sudah berformat' in items[-1]['pesan']
    assert sorted(p.name for p in (tmp_path / 'Hasil').rglob('*') if p.is_file()) == ['a.html', 'a.md']
    assert klien.json('POST', '/api/mulai', {'gambar': True, 'ocr': False, 'baru': False, 'ke': 'exe'})[0] == 400


def test_gambar_dimatikan(klien, tmp_path):
    klien.unggah('uji.html', f'<title>Tab</title><h1>Isi</h1><script>x</script><img src="{GAMBAR}">'.encode())
    i = klien.konversi(ke='md', gambar=False)[0]
    assert klien.json('GET', f"/api/hasil/{i['hash']}")[1]['teks'].strip() == '# Isi'


def test_baris_pdf_yang_terpotong_disambung():
    para = lambda teks, t='Para': {'t': t, 'c': s.dokumen._kata(teks)}
    blok = [para('Data ini dipakai untuk membangun model yang dapat memprediksi tanaman'), para('Paling cocok.'),
            para('Paragraf baru.'), {'t': 'BulletList', 'c': [[para('butir yang', 'Plain')]]}, para('belum selesai.'),
            {'t': 'Para', 'c': [{'t': 'Strong', 'c': s.dokumen._kata('Judul tebal')}]}, para('isi')]
    hasil = s.dokumen._sambung_baris(blok)
    assert [s.dokumen._isi_teks(b) for b in hasil] == [
        'Data ini dipakai untuk membangun model yang dapat memprediksi tanaman Paling cocok.', 'Paragraf baru.',
        'butir yang belum selesai.', 'Judul tebal', 'isi']
