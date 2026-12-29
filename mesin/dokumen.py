"""Mengubah dokumen antarformat memakai Pandoc. PDF dan IPYNB dibaca oleh ../pdf_ipynb_to_md.py.

Alurnya: file asal -> susunan dokumen (JSON Pandoc) -> format tujuan. Isi file asal tidak dipercaya:
dibaca dengan --sandbox, dan gambar dari internet tidak diambil."""
import base64
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, unquote

import gaya
import pdf_ipynb_to_md as mesin

SINI = Path(__file__).resolve().parent
try:
    import pypandoc
    PANDOC = pypandoc.get_pandoc_path()
except (ImportError, OSError):
    PANDOC = None               # tetap jalan, hanya ke Markdown
EDGE = next((str(p) for v in ('ProgramFiles(x86)', 'ProgramFiles') if os.environ.get(v)
             and (p := Path(os.environ[v], 'Microsoft/Edge/Application/msedge.exe')).is_file()), None)

NAMA = {'pdf': 'PDF', 'ipynb': 'IPYNB', 'docx': 'Word', 'odt': 'ODT', 'epub': 'EPUB', 'rtf': 'RTF',
        'html': 'HTML', 'md': 'Markdown', 'txt': 'teks polos'}
MASUK = ['pdf', 'ipynb'] + (['docx', 'odt', 'epub', 'rtf', 'html', 'md', 'txt'] if PANDOC else [])
KELUAR = ['md'] + ([f for f in ('docx', 'pdf', 'html', 'txt', 'odt', 'epub', 'rtf') if f != 'pdf' or EDGE]
                   if PANDOC else [])
TANPA_GAMBAR = {'txt'}
BATAS_EDGE = 300
PENYUSUN_PDF = 'html'   # versi publik memakai typst
PANJANG_BARIS = 55      # baris PDF sepanjang ini tanpa tanda baca akhir dianggap terpotong


def _jalankan(cmd, cek, cwd, batas=None):
    """Jalankan program luar. cek() dipanggil berkala supaya bisa dihentikan pengguna."""
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        while True:
            try:
                keluar, galat = p.communicate(timeout=0.3)
                break
            except subprocess.TimeoutExpired:
                cek()
                if batas is not None and (batas := batas - 0.3) <= 0:
                    raise TimeoutError('Membuat PDF terlalu lama. Coba format lain.') from None
    except BaseException:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(p.pid)], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        p.communicate()
        raise
    if galat:
        logging.info('%s: %s', Path(cmd[0]).stem, galat.decode('utf-8', 'replace').strip()[:2000])
    return p.returncode, keluar


def _pandoc(cek, cwd, *args):
    kode, keluar = _jalankan([PANDOC, *map(str, args)], cek, cwd)
    if kode:
        raise ValueError('File rusak, terkunci, atau isinya bukan format yang sesuai dengan ekstensinya.')
    return keluar


def _teks(src):
    b = src.read_bytes()
    if b[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return b.decode('utf-16', 'replace')
    try:
        return b.decode('utf-8-sig')
    except UnicodeDecodeError:
        return b.decode('cp1252', 'replace')


def _kata(baris):
    hasil = []
    for k in baris.split():
        hasil += [{'t': 'Space'}, {'t': 'Str', 'c': k}]
    return hasil[1:]


def _tata_pdf(src, tujuan, kerja, bar):
    """PDF -> DOCX lewat tata_pdf.py. False kalau tampilannya tidak bisa disalin (misalnya hasil scan)."""
    catatan = kerja / '.maju'
    lalu = None

    def cek():
        nonlocal lalu
        bar.cek()
        try:
            n, total = map(int, catatan.read_text().split())
        except (OSError, ValueError):
            return
        if lalu is None:
            bar.reset(total=total)
        bar.update(n - (lalu or 0))
        lalu = n
    kode, keluar = _jalankan([sys.executable, '-I', SINI / 'tata_pdf.py', src.resolve(), tujuan, catatan], cek, kerja)
    if kode == 4:
        raise ValueError(keluar.decode('utf-8', 'replace'))
    return kode == 0 and tujuan.is_file()


def _tandai(jenis, src, kerja):
    """Salinan file asal yang gayanya sudah ditandai. Kalau gagal, isinya tetap dikonversi tanpa gaya."""
    try:
        salinan = kerja / f'.tanda.{jenis}'
        if g := gaya.tandai(jenis, src, salinan):
            return salinan, g
    except Exception as e:
        logging.warning('%s: gaya tidak terbaca: %s: %s', src.name, type(e).__name__, e)
    return src, None


def _susunan(src, kerja, bar, gambar, ocr, bergaya=False):
    """Baca file asal menjadi susunan dokumen dan gayanya. Gambar di dalamnya ditulis ke folder kerja."""
    jenis, g = src.suffix.lower().lstrip('.'), None
    if jenis == 'txt':
        blok = [[_kata(b) for b in p.split('\n') if b.strip()] for p in re.split(r'\n\s*\n', _teks(src))]
        return {'pandoc-api-version': [1, 23, 1], 'meta': {}, 'blocks': [
            {'t': 'Para', 'c': [x for n, b in enumerate(p) for x in ([{'t': 'LineBreak'}] if n else []) + b]}
            for p in blok if p]}, None
    if jenis in ('pdf', 'ipynb', 'md'):
        if jenis == 'md':
            md = _teks(src)
        else:
            fn = mesin.convert_pdf if jenis == 'pdf' else mesin.convert_ipynb
            md, _ = fn(src, kerja, src.stem, bar, gambar, ocr)
        (kerja / '.asal.md').write_text(md, encoding='utf-8')
        # lewat HTML supaya tag di dalam Markdown (<br>, <table>) ikut terbaca sebagai isi
        html = _pandoc(bar.cek, kerja, '--sandbox', '-f', 'gfm', '-t', 'html', '--mathml',
                       '--syntax-highlighting=none', '.asal.md').decode()
    elif jenis == 'html':
        html = re.sub(r'(?is)<title\b.*?</title>', '', _teks(src))
        if bergaya and html.strip():
            try:
                html, g = gaya.tandai_html(html)
            except Exception as e:
                logging.warning('%s: gaya tidak terbaca: %s: %s', src.name, type(e).__name__, e)
    else:
        if bergaya:
            src, g = _tandai(jenis, src, kerja)
        d = json.loads(_pandoc(bar.cek, kerja, '--sandbox', '-f', jenis, '-t', 'json', '--extract-media=.media',
                               src.resolve()))
        if g:
            d['blocks'] = gaya.satukan(d['blocks'])
        if jenis != 'epub':         # judul dokumen Word dan ODT tersimpan terpisah dari isinya
            depan = []
            for k in ('title', 'subtitle', 'author', 'date'):
                for v in (lambda m: m['c'] if m.get('t') == 'MetaList' else [m])(d['meta'].get(k, {})):
                    if v.get('t') == 'MetaInlines':
                        depan.append({'t': 'Header', 'c': [1, ['', [], []], v['c']]} if k == 'title'
                                     else {'t': 'Para', 'c': v['c']})
            d['blocks'] = depan + d['blocks']
        return d, g
    (kerja / '.asal.html').write_text(html, encoding='utf-8')
    return json.loads(_pandoc(bar.cek, kerja, '--sandbox', '-f', 'html', '-t', 'json', '.asal.html')), g


def _rapikan(x, tukar):
    """Telusuri susunan dokumen. tukar(simpul) mengembalikan daftar pengganti, atau None kalau tetap."""
    if isinstance(x, dict):
        return {k: _rapikan(v, tukar) for k, v in x.items()}
    if not isinstance(x, list):
        return x
    hasil = []
    for v in x:
        ganti = tukar(v) if isinstance(v, dict) and 't' in v else None
        if ganti is None:
            hasil.append(_rapikan(v, tukar))
        else:
            hasil += _rapikan(ganti, tukar)
    return hasil


def _ambil_gambar(kerja, stem, simpan):
    """Pengganti untuk simpul gambar. Hanya gambar yang ada di dalam file asal yang dipakai."""
    nama = {}

    def cari(src):
        if m := re.match(r'data:image/([\w.+-]+);base64,(.+)', src, re.S):
            try:
                return base64.b64decode(m[2]), '.' + mesin.mime_ext(m[1])
            except ValueError:
                return None
        try:
            p = (kerja / unquote(src)).resolve()
            if p.is_relative_to(kerja.resolve()) and p.is_file():
                return p.read_bytes(), p.suffix.lower()
        except (OSError, ValueError):
            pass
        return None

    def tukar(v):
        t = v['t']
        if t in ('RawBlock', 'RawInline') and not v.get('siap'):
            return []
        if t in ('Div', 'Span'):
            return v['c'][1]
        if t == 'Figure':
            return v['c'][2]
        if t == 'Image' and not v.get('siap'):
            (_, _, sifat), alt, (src, judul) = v['c']
            ukuran = [k for k in sifat if k[0] in ('width', 'height') and re.fullmatch(r'[\d.]+(in|cm|mm|pt|px|%)?', k[1])]
            if not simpan:
                return []
            if src not in nama:
                isi = cari(src)
                nama[src] = f'{stem}_img_{sum(map(bool, nama.values())) + 1:03d}{isi[1]}' if isi else ''
                if isi:
                    (kerja / 'gambar').mkdir(exist_ok=True)
                    (kerja / 'gambar' / nama[src]).write_bytes(isi[0])
            if not nama[src]:
                return alt
            return [{'t': 'Image', 'siap': True, 'c': [['', [], ukuran], alt, [quote(nama[src]), judul]]}]
        return None

    return tukar, nama


def _isi_teks(x):
    if isinstance(x, dict):
        return x['c'] if x['t'] == 'Str' else ' ' if x['t'] in ('Space', 'SoftBreak', 'LineBreak') else _isi_teks(
            x.get('c', ''))
    return ''.join(_isi_teks(v) for v in x if isinstance(v, (dict, list))) if isinstance(x, list) else ''


def _sambung_baris(blok):
    """Di PDF berspasi lebar tiap baris terbaca sebagai paragraf. Baris yang kalimatnya belum selesai
    disambung dengan baris berikutnya, termasuk lanjutan butir daftar."""
    hasil = []
    for b in blok:
        ujung = hasil[-1] if hasil else None
        while ujung and ujung['t'] in ('OrderedList', 'BulletList'):
            butir = (ujung['c'][1] if ujung['t'] == 'OrderedList' else ujung['c'])[-1]
            ujung = butir[-1] if butir else None
        if b['t'] == 'Para' and ujung and ujung['t'] in ('Para', 'Plain'):
            atas, bawah = _isi_teks(ujung['c']).strip(), _isi_teks(b['c']).strip()
            tebal = any(all(x['t'] in ('Strong', 'Space') for x in p['c']) for p in (ujung, b))     # subjudul
            if atas and bawah and not tebal and atas[-1] not in '.!?:;' and (bawah[0].islower() or len(atas) >= PANJANG_BARIS):
                ujung['c'] += [{'t': 'Space'}, *b['c']]
                continue
        hasil.append(b)
    return hasil


def _lebar_otomatis(x):
    """Buang lebar kolom tetap. Dari Markdown angkanya hanya tebakan, dan tabel jadi ditulis sebagai HTML."""
    if isinstance(x, dict):
        return {'t': 'ColWidthDefault'} if x.get('t') == 'ColWidth' else {k: _lebar_otomatis(v) for k, v in x.items()}
    return [_lebar_otomatis(v) for v in x] if isinstance(x, list) else x


def _tanpa_tanda(x):
    if isinstance(x, dict):
        return {k: _tanpa_tanda(v) for k, v in x.items() if k != 'siap'}
    return [_tanpa_tanda(v) for v in x] if isinstance(x, list) else x


def _cetak_pdf(html, tujuan, kerja, cek):
    # Edge dipakai tanpa jaringan: nama situs apa pun dianggap tidak ada
    profil = Path(tempfile.mkdtemp(prefix='cetak-'))
    try:
        _jalankan([EDGE, '--headless=new', '--disable-gpu', '--no-first-run', '--disable-extensions',
                   '--host-resolver-rules=MAP * ~NOTFOUND', f'--user-data-dir={profil}', '--no-pdf-header-footer',
                   '--generate-pdf-document-outline', f'--print-to-pdf={tujuan}', html.as_uri()], cek, kerja, BATAS_EDGE)
    finally:
        shutil.rmtree(profil, ignore_errors=True)
    if not tujuan.is_file():
        raise ValueError('PDF tidak berhasil dibuat. Coba format lain, misalnya Word.')


def _tulis_html(d, tulis, stem, tujuan, g=None):
    css = SINI / 'dokumen.css'
    if g:
        (tujuan.parent / '.gaya.css').write_text(css.read_text(encoding='utf-8') + gaya.css_dokumen(g), encoding='utf-8')
        css = tujuan.parent / '.gaya.css'
    tulis(d, tujuan, '-t', 'html', '--standalone', '--embed-resources', '--mathml', '--syntax-highlighting=none',
          '-M', f'pagetitle={stem}', '-M', 'lang=id', '-c', css)
    if g:
        css.unlink()


def _buat_pdf(d, tulis, tempat, stem, hasil, kerja, cek, g=None):       # diganti di versi publik (publik/mesin_publik.py)
    _tulis_html(d, tulis, stem, tempat / 'cetak.html', g)
    _cetak_pdf(tempat / 'cetak.html', hasil, kerja, cek)


def buat(ke, pratinjau=None):
    """Kembalikan pembuat hasil untuk mesin.convert_file. pratinjau: tempat menyimpan versi teksnya."""
    def kerjakan(src, keluar, bar, gambar, ocr):
        stem, jenis = src.stem, src.suffix.lower().lstrip('.')
        if jenis == ke:
            raise ValueError(f'File ini sudah berformat {NAMA[ke]}. Pilih format tujuan lain.')
        gambar = gambar and ke not in TANPA_GAMBAR
        if ke == 'md' and jenis in ('pdf', 'ipynb'):
            fn = mesin.convert_pdf if jenis == 'pdf' else mesin.convert_ipynb
            md, files = fn(src, keluar, stem, bar, gambar, ocr)
            (keluar / f'{stem}.md').write_text(md, encoding='utf-8')
            return [f'{stem}.md'] + files
        with tempfile.TemporaryDirectory(prefix='dokumen-') as t:
            kerja = Path(t).resolve()
            hasil = keluar / f'{stem}.{ke}'
            bergaya, selesai = ke not in ('md', 'txt'), False
            if jenis == 'pdf' and bergaya:
                salinan = kerja / f'{stem}.docx'
                if _tata_pdf(src, salinan, kerja, bar):
                    src = salinan
                    if ke == 'docx' and gambar:
                        shutil.copy(salinan, hasil)
                        selesai = True
            d, g = _susunan(src, kerja, bar, gambar, ocr, bergaya)
            jenis = src.suffix.lower().lstrip('.')
            d['meta'] = {}
            tukar, nama = _ambil_gambar(kerja, stem, gambar)
            d['blocks'] = _rapikan(d['blocks'], tukar)
            if jenis == 'pdf':
                d['blocks'] = _sambung_baris(d['blocks'])
            if ke == 'md' or jenis in ('pdf', 'ipynb', 'md'):
                d['blocks'] = _lebar_otomatis(d['blocks'])
            if g:
                d['blocks'] = gaya.lebar_kolom(d['blocks'], g)
                if jenis in ('docx', 'odt'):
                    d['blocks'] = gaya.buka_kutipan(d['blocks'])
            tempat = kerja / 'gambar'
            tempat.mkdir(exist_ok=True)

            def tulis(susunan, tujuan, *args):
                (tempat / '.isi.json').write_text(json.dumps(_tanpa_tanda(susunan)), encoding='utf-8')
                _pandoc(bar.cek, tempat, '-f', 'json', '.isi.json', '-o', tujuan, *args)

            gfm = ('-t', 'gfm-tex_math_gfm+tex_math_dollars', '--wrap=none')
            if ke == 'md':
                tulis(d, hasil, *gfm)
                gbr = [n for n in nama.values() if n]
                for n in gbr:
                    shutil.copy(tempat / n, keluar / n)
                return [hasil.name] + gbr
            jadi = d
            if g and ke in ('html', 'epub', 'rtf', 'pdf'):
                jadi = {**d, 'blocks': gaya.susun(d['blocks'], g, PENYUSUN_PDF if ke == 'pdf' else ke)}
            if selesai:                 # PDF ke Word sudah jadi di tata_pdf.py
                pass
            elif ke == 'html':
                _tulis_html(jadi, tulis, stem, hasil, g)
            elif ke == 'pdf':
                _buat_pdf(jadi, tulis, tempat, stem, hasil, kerja, bar.cek, g)
            elif ke == 'txt':
                tulis(d, hasil, '-t', 'plain', '--wrap=none')
            else:
                tambahan = {'docx': ['--reference-doc', SINI / 'acuan.docx'], 'epub': ['--metadata', f'title={stem}'],
                            'rtf': ['--standalone'], 'odt': []}[ke]
                if g and ke == 'epub':
                    (kerja / 'epub.css').write_text(gaya.css_dokumen(g), encoding='utf-8')
                    tambahan += ['-c', kerja / 'epub.css']
                tulis(jadi, hasil, '-t', ke, *tambahan)
                if g and ke in ('docx', 'odt', 'rtf'):
                    gaya.terapkan(ke, hasil, g)
            if pratinjau:
                polos = _rapikan(gaya.bersihkan(d['blocks']), lambda v: [] if v['t'] == 'Image' else None)
                polos = _lebar_otomatis(polos)
                pratinjau.parent.mkdir(exist_ok=True)
                tulis({**d, 'blocks': polos}, pratinjau, *gfm)
            return [hasil.name]
    return kerjakan
