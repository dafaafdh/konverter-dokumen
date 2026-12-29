"""Menguji versi publik di browser sungguhan. Perlu Playwright dan internet; tanpa Playwright, tes ini dilewati.

Jalankan `npm run publik` di Web/ui dulu, lalu: python -m pytest tests/test_publik.py"""
import functools
import io
import threading
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pw = pytest.importorskip('playwright.sync_api')
DIST = Path(__file__).resolve().parents[1] / 'publik' / 'dist'
MD = '# Judul\n\nKalimat **tebal** é.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n'


class Pelayan(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, '.js': 'text/javascript'}

    def log_message(self, *_):
        pass


def test_ubah_lewat_tampilan_tanpa_mengirim_data(tmp_path):
    if not DIST.exists():
        pytest.skip('jalankan npm run publik dulu')
    server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Pelayan, directory=str(DIST)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (tmp_path / 'satu.md').write_text(MD, encoding='utf-8')
    (tmp_path / 'dua.html').write_text('<h1>Dua</h1><p>isi</p>', encoding='utf-8')
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch()
            hal = browser.new_page()
            keluar = []
            hal.on('request', lambda r: keluar.append(r.url) if r.method != 'GET' or r.post_data_buffer else None)
            hal.goto(f'http://127.0.0.1:{server.server_port}/')
            hal.set_input_files('#i-file', [str(tmp_path / 'satu.md'), str(tmp_path / 'dua.html')])
            for nama, awal in (('Word', b'PK'), ('PDF', b'%PDF')):
                hal.wait_for_selector('#kerja[data-keadaan="siap"]')
                hal.locator('#tujuan-isi label', has_text=nama).first.click()
                hal.click('#mulai')
                hal.wait_for_selector('#kerja[data-keadaan="selesai"]', timeout=100_000)
                assert hal.inner_text('#s-gagal') == '0'
                with hal.expect_download() as d:
                    hal.click('#unduh-semua')
                with zipfile.ZipFile(io.BytesIO(Path(d.value.path()).read_bytes())) as z:
                    assert z.testzip() is None and len(z.namelist()) == 2
                    assert all(z.read(n).startswith(awal) for n in z.namelist())
                    contoh = z.read(next(n for n in z.namelist() if 'dua' in n))
                hal.click('#bersihkan')
                hal.set_input_files('#i-file', [str(tmp_path / 'satu.md'), str(tmp_path / 'dua.html')])
            # PDF ke Word: tampilannya disalin di browser juga
            (tmp_path / 'balik.pdf').write_bytes(contoh)
            hal.set_input_files('#i-file', [str(tmp_path / 'balik.pdf')])
            hal.wait_for_selector('#kerja[data-keadaan="siap"]')
            hal.locator('#tujuan-isi label', has_text='Word').first.click()
            hal.click('#mulai')
            hal.wait_for_selector('#kerja[data-keadaan="selesai"]', timeout=100_000)
            with hal.expect_download() as d:
                hal.click('#unduh-semua')
            with zipfile.ZipFile(io.BytesIO(Path(d.value.path()).read_bytes())) as z:
                word = z.read(next(n for n in z.namelist() if 'balik' in n))
            with zipfile.ZipFile(io.BytesIO(word)) as z:
                xml = z.read('word/document.xml').decode()
            assert 'Dua' in xml and 'w:ascii=' in xml and 'w:sz ' in xml
            assert keluar == []
            browser.close()
    finally:
        server.shutdown()
