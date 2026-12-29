"""Website lokal Konverter Dokumen. Mesinnya ada di dokumen.py dan ../pdf_ipynb_to_md.py.

Hanya bisa dibuka dari komputer ini (127.0.0.1). Hentikan dengan Ctrl+C atau tutup jendelanya."""
import ctypes
import json
import logging
import mimetypes
import os
import re
import shutil
import sys
import tempfile
import threading
import webbrowser
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import urlopen

NAMA = 'pdf-ipynb-to-md'
PORT = 8765


def milik_kita(port):
    try:
        with urlopen(f'http://127.0.0.1:{port}/api/keadaan', timeout=2) as r:
            return json.load(r).get('nama') == NAMA
    except (OSError, ValueError, AttributeError):
        return False


def opsi(nama, bawaan):
    return sys.argv[sys.argv.index(nama) + 1] if nama in sys.argv else bawaan


def sudah_berjalan(port):
    if not milik_kita(port):
        return False
    print(f'Sudah berjalan di http://localhost:{port}')
    if '--tanpa-browser' not in sys.argv:
        webbrowser.open(f'http://localhost:{port}')
    return True


if __name__ == '__main__' and sudah_berjalan(int(opsi('--port', PORT))):
    sys.exit()          # sebelum mesin konversi dimuat, supaya langsung terbuka

SINI = Path(__file__).resolve().parent
sys.path.insert(0, str(SINI.parent))
import dokumen
import pdf_ipynb_to_md as mesin

ASET = SINI / 'ui' / 'dist'
UNGGAHAN = SINI / 'unggahan'        # salinan sementara, dihapus setelah selesai
PRATINJAU = SINI / 'pratinjau'      # versi teks dari hasil Word, PDF, dan lainnya
CATATAN = SINI / 'catatan-masalah.log'
BATAS_PRATINJAU = 150_000
POTONG = 1 << 20
mesin.SUPPORTED = {f'.{f}' for f in dokumen.MASUK}     # berlaku juga untuk isi Input Baru
TERLARANG = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
NAMA_KHUSUS = re.compile(r'(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?')
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class Salah(Exception):
    """Permintaan yang tidak bisa dipenuhi; pesannya ditampilkan ke pengguna."""


def pesan_gagal(e):
    if isinstance(e, PermissionError):
        return 'Hasil lamanya sedang dibuka program lain. Tutup file itu, lalu ulangi.'
    if isinstance(e, FileNotFoundError):
        return 'File tidak ditemukan. Tambahkan lagi, lalu ulangi.'
    if isinstance(e, OSError) and getattr(e, 'winerror', None) == 112:
        return 'Ruang disk habis. Kosongkan sebagian, lalu ulangi.'
    if type(e).__name__ in ('FileDataError', 'EmptyFileError', 'NotJSONError', 'ValidationError'):
        return 'File rusak atau isinya bukan format yang sesuai dengan ekstensinya.'
    return str(e) or type(e).__name__


def rapikan(nama, batas=80):
    """Jadikan satu bagian jalur aman sebagai nama file Windows."""
    nama = TERLARANG.sub('_', nama).strip().rstrip('. ')
    if NAMA_KHUSUS.fullmatch(nama):
        nama = '_' + nama
    if len(nama) > batas:
        akhir = Path(nama).suffix
        akhir = akhir if len(akhir) <= 8 else ''
        nama = nama[:batas - len(akhir)].rstrip('. ') + akhir
    return nama


def urai_jalur(jalur):
    """'Folder/Sub/file.pdf' -> (['Folder', 'Sub'], 'file.pdf'). '..' dan jalur mutlak dibuang."""
    bagian = [rapikan(b) for b in re.split(r'[/\\]', jalur) if b.strip(' .')]
    bagian = [b for b in bagian if b]
    if not bagian or Path(bagian[-1]).suffix.lower() not in mesin.SUPPORTED:
        raise Salah(f"Jenis file ini belum didukung. Yang bisa: {', '.join(dokumen.MASUK).upper()}.")
    return bagian[:-1], bagian[-1]


def nama_unik(folder, nama, dipakai):
    p, hasil, k = Path(nama), nama, 2
    while (kunci := f'{folder}/{hasil}'.lower()) in dipakai:
        hasil, k = f'{p.stem} ({k}){p.suffix}', k + 1
    dipakai.add(kunci)
    return hasil


class Kemajuan:
    """Pengganti tqdm: meneruskan kemajuan ke antrean dan membawa permintaan berhenti."""

    def __init__(self, item, stop):
        self.item, self.stop = item, stop

    def reset(self, total=0):
        self.item.update(selesai=0, total=total)

    def update(self, n):
        self.item['selesai'] += n
        self.cek()

    def cek(self):
        if self.stop.is_set():
            raise mesin.Batal


class Antrean:
    def __init__(self):
        self.kunci = threading.RLock()
        self.items, self.nomor = [], 0
        self.stop, self.kerja, self.berjalan = threading.Event(), None, False
        mesin.log = self.catat
        mesin.migrate_hasil()
        mesin.repair_index()
        shutil.rmtree(UNGGAHAN, ignore_errors=True)
        if mesin.INPUT.is_dir():
            for k in mesin.collect():
                for f in k['files']:
                    self._masukkan(f, [] if f.parent == mesin.INPUT else [f.parent.name], f.name, sementara=False)

    # ---- antrean ----

    def _masukkan(self, path, folder, nama, sementara=True):
        with self.kunci:
            self.nomor += 1
            self.items.append({
                'id': self.nomor, 'nama': nama, 'folder': '/'.join(folder), 'path': path,
                'ukuran': path.stat().st_size, 'status': 'menunggu', 'selesai': 0, 'total': 0,
                'satuan': {'.pdf': 'halaman', '.ipynb': 'sel'}.get(path.suffix.lower(), 'bagian'),
                'pesan': '', 'hash': '', 'periksa': [], 'sementara': sementara})
            return self.nomor

    def terima(self, jalur, aliran, panjang):
        """Simpan satu unggahan. Nama aslinya dipertahankan karena dipakai mesin untuk menamai hasil."""
        folder, nama = urai_jalur(jalur)
        if not panjang:
            raise Salah('File kosong.')
        UNGGAHAN.mkdir(exist_ok=True)
        ruang = Path(tempfile.mkdtemp(dir=UNGGAHAN))
        try:
            with open(ruang / nama, 'wb') as f:
                while panjang:
                    data = aliran.read(min(POTONG, panjang))
                    if not data:
                        raise ConnectionError('unggahan terputus')
                    f.write(data)
                    panjang -= len(data)
        except BaseException:
            shutil.rmtree(ruang, ignore_errors=True)
            raise
        return self._masukkan(ruang / nama, folder, nama)

    @staticmethod
    def _buang_salinan(item):
        if item['sementara']:
            shutil.rmtree(item['path'].parent, ignore_errors=True)

    def hapus(self, ids):
        ids = set(ids)
        with self.kunci:
            buang = [i for i in self.items if i['id'] in ids and i['status'] != 'jalan']
            self.items = [i for i in self.items if i not in buang]
        for i in buang:
            self._buang_salinan(i)

    def keadaan(self):
        with self.kunci:
            return {'nama': NAMA, 'jalan': self.berjalan, 'berhenti': self.stop.is_set() and self.berjalan,
                    'basis': str(mesin.HASIL), 'masuk': dokumen.MASUK, 'keluar': dokumen.KELUAR,
                    'items': [{k: v for k, v in i.items() if k not in ('path', 'sementara')} for i in self.items]}

    def catat(self, pesan):
        logging.info(pesan)
        with self.kunci:
            aktif = next((i for i in self.items if i['status'] == 'jalan'), None)
            if aktif and pesan.endswith(('memakai teks polos', 'gambar dilewati')):
                m = re.search(r'hal\. (\d+)', pesan)
                if m and int(m[1]) not in aktif['periksa']:
                    aktif['periksa'].append(int(m[1]))

    # ---- konversi ----

    def mulai(self, gambar, ocr, baru, ulangi=(), ke='md'):
        if ke not in dokumen.KELUAR:
            raise Salah('Format tujuan itu belum didukung.')
        with self.kunci:
            for i in self.items:
                if i['id'] in ulangi and i['status'] == 'gagal':
                    i.update(status='menunggu', pesan='', selesai=0, total=0)
            if self.berjalan or not any(i['status'] == 'menunggu' for i in self.items):
                return
            self.stop.clear()
            self.berjalan = True
            mode = next(k for k, v in mesin.MODES.items() if v == (bool(gambar), bool(ocr)))
            self.kerja = threading.Thread(target=self._kerjakan, args=(mode, bool(baru), ke), daemon=True)
            self.kerja.start()

    def _kerjakan(self, mode, baru, ke):
        # cegah laptop tidur selama konversi (ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        self.cap, self.dipakai, self.sudah, self.wadah = datetime.now().strftime('%Y%m%d_%H%M%S'), set(), {}, None
        try:
            while self._berikutnya():
                self._satu(self.aktif, mode, baru, ke)
        except Exception:
            logging.exception('antrean berhenti')
            with self.kunci:
                self._akhiri()
        finally:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)

    def _berikutnya(self):
        """Ambil file berikutnya, termasuk yang baru ditambahkan. Kalau habis, tutup dalam satu kunci
        supaya permintaan mulai yang datang bersamaan tidak hilang."""
        with self.kunci:
            self.aktif = None if self.stop.is_set() else next(
                (i for i in self.items if i['status'] == 'menunggu'), None)
            if self.aktif is None:
                self._akhiri()
                return False
            self.aktif.update(status='jalan', selesai=0, total=0, pesan='', periksa=[])
            return True

    def _akhiri(self):
        mesin.lepas_pekerja()
        self.berjalan = False

    def _target(self, item):
        if self.wadah is None:
            self.wadah = mesin.next_hasil_dir()
            self.wadah.mkdir(parents=True)
        d = self.wadah.joinpath(*filter(None, item['folder'].split('/')))
        if len(str(d)) + 2 * len(item['nama']) > 215:      # batas panjang jalur Windows
            d = self.wadah
        return d / nama_unik(d, item['nama'], self.dipakai)

    def _satu(self, item, mode, baru, ke):
        f = item['path']
        try:
            # Markdown memakai kunci polos, sama dengan skrip terminal. Format lain punya catatan sendiri.
            h = mesin.sha256(f) + ('' if ke == 'md' else f'_{ke}')
            if h in self.sudah:
                item.update(status='sama', hash=h, pesan=f'Isinya sama dengan {self.sudah[h]}.')
            else:
                st, _, files = mesin.convert_file(
                    f, h, lambda: self._target(item), Kemajuan(item, self.stop), mode, baru,
                    dokumen.buat(ke, PRATINJAU / f'{h}.md'), {'format': ke})
                self.sudah[h] = f"{item['folder']}/{item['nama']}".lstrip('/')
                n = len(files) - 1
                item.update(status='selesai', hash=h, pesan=' '.join(filter(None, [
                    'Hasil lama diganti.' if st == 'OVERWRITE' else '', f'{n} gambar disimpan.' if n else ''])))
            if item['sementara']:
                self._buang_salinan(item)
            else:
                self._arsipkan(f)
        except mesin.Batal:
            item.update(status='menunggu', selesai=0, total=0)
        except Exception as e:
            logging.exception('gagal: %s', item['nama'])
            item.update(status='gagal', pesan=pesan_gagal(e))

    def _arsipkan(self, f):
        induk = f.parent
        mesin.archive(f, '' if induk == mesin.INPUT else induk.name, self.cap)
        if induk != mesin.INPUT and not any(induk.iterdir()):
            induk.rmdir()

    # ---- hasil ----

    @staticmethod
    def entri(h):
        v = mesin.load_index().get(h)
        if not v or not v['files']:
            raise Salah('Hasil ini tidak ada di catatan.')
        d = (mesin.BASE / v['dir']).resolve()
        if not d.is_relative_to(mesin.BASE):
            raise Salah('Lokasi hasil di luar folder data.')
        if not (d / v['files'][0]).is_file():
            raise Salah('File hasilnya sudah dipindah atau dihapus. Konversi ulang file aslinya.')
        return v, d

    @staticmethod
    def riwayat():
        daftar = []
        for h, v in mesin.load_index().items():
            d = mesin.BASE / v['dir']
            md = d / v['files'][0] if v['files'] else d
            ada = md.is_file()
            waktu = v.get('waktu') or (
                datetime.fromtimestamp(md.stat().st_mtime).isoformat(timespec='seconds') if ada else '')
            daftar.append({'hash': h, 'nama': v['source'], 'folder': mesin.hasil_root(Path(v['dir'])).name,
                           'format': v.get('format', 'md'),
                           'gambar': max(0, len(v['files']) - 1), 'waktu': waktu, 'ada': ada})
        return sorted(daftar, key=lambda x: x['waktu'], reverse=True)

    def teks(self, h):
        """File teks yang ditampilkan dan disalin. Hasil selain Markdown memakai versi teksnya."""
        v, d = self.entri(h)
        f = d / v['files'][0] if v.get('format', 'md') == 'md' else PRATINJAU / f'{h}.md'
        if not f.is_file():
            raise Salah('Pratinjaunya tidak tersedia. Unduh filenya atau buka foldernya.')
        return f

    def pratinjau(self, h):
        teks = self.teks(h).read_text(encoding='utf-8')
        potong = len(teks) > BATAS_PRATINJAU
        if potong:
            teks = teks[:teks.rfind('\n', 0, BATAS_PRATINJAU)]
        return {'teks': teks, 'terpotong': potong}

    def bungkus(self, ids, hashes):
        """Hasil: (file terbuka, nama unduhan). Satu hasil tanpa gambar terpisah dikirim apa adanya."""
        with self.kunci:
            pilihan = [(i['hash'], i['folder'], i['nama']) for i in self.items if i['id'] in ids and i['hash']]
        idx = mesin.load_index()
        pilihan += [(h, '', idx[h]['source']) for h in hashes if h in idx]
        isi, dipakai = [], set()
        for h, folder, nama in pilihan:
            try:
                v, d = self.entri(h)
            except Salah:
                continue
            isi.append((d, v['files'], f'{folder}/{nama_unik(folder, nama, dipakai)}'.lstrip('/')))
        if not isi:
            raise Salah('Tidak ada hasil yang bisa diunduh.')
        satu = len(isi) == 1
        if satu and len(isi[0][1]) == 1:
            d, files, _ = isi[0]
            return open(d / files[0], 'rb'), files[0]
        tmp = tempfile.TemporaryFile()
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for d, files, jalur in isi:
                for n in files:
                    if (d / n).is_file():
                        z.write(d / n, n if satu else f'{jalur}/{n}')
        akar = {j.split('/')[0] for _, _, j in isi}
        nama = Path(isi[0][2]).stem if satu else (
            akar.pop() if len(akar) == 1 else f'Dokumen {datetime.now():%Y-%m-%d %H.%M}')
        return tmp, f'{nama}.zip'


class Tangan(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    antrean = None

    def log_message(self, *_):
        pass

    # ---- kirim ----

    def kepala(self, kode, jenis, panjang, csp=CSP, simpan='no-store', unduh=''):
        self.send_response(kode)
        for k, v in (('Content-Type', jenis), ('Content-Length', str(panjang)), ('Cache-Control', simpan),
                     ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'no-referrer'),
                     ('Content-Security-Policy', csp)):
            self.send_header(k, v)
        if unduh:
            self.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{quote(unduh)}")
        if self.close_connection:
            self.send_header('Connection', 'close')
        self.end_headers()

    def json(self, data, kode=200):
        b = json.dumps(data, ensure_ascii=False).encode()
        self.kepala(kode, 'application/json; charset=utf-8', len(b))
        self.wfile.write(b)

    def berkas(self, path, **lain):
        b = path.read_bytes()
        jenis = {'.md': 'text/plain', '.js': 'text/javascript', '.woff2': 'font/woff2'}.get(
            path.suffix) or mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        if jenis.startswith('text/'):
            jenis += '; charset=utf-8'
        self.kepala(200, jenis, len(b), **lain)
        self.wfile.write(b)

    # ---- terima ----

    def sah(self, tulis=False):
        """Tolak halaman web lain yang mencoba memakai server ini lewat browser."""
        port = self.server.server_address[1]
        if self.headers.get('Host') not in (f'127.0.0.1:{port}', f'localhost:{port}'):
            return False
        return not tulis or self.headers.get('X-Aplikasi') == NAMA

    def jalankan(self, fn):
        try:
            fn()
        except Salah as e:
            self.json({'pesan': str(e)}, 400)
        except ConnectionError:
            self.close_connection = True
        except Exception as e:
            logging.exception('permintaan gagal: %s', self.path)
            self.close_connection = True
            try:
                self.json({'pesan': pesan_gagal(e)}, 500)
            except OSError:
                pass

    def do_GET(self):
        if not self.sah():
            return self.json({'pesan': 'Alamat tidak dikenal.'}, 403)
        self.jalankan(self.ambil)

    def ambil(self):
        a, jalur = self.antrean, unquote(urlsplit(self.path).path)
        if jalur == '/api/keadaan':
            return self.json(a.keadaan())
        if jalur == '/api/riwayat':
            return self.json(a.riwayat())
        if m := re.fullmatch(r'/api/hasil/(\w+)', jalur):
            return self.json(a.pratinjau(m[1]))
        if m := re.fullmatch(r'/api/teks/(\w+)', jalur):
            return self.berkas(a.teks(m[1]))
        if m := re.fullmatch(r'/api/gambar/(\w+)/(.+)', jalur):
            v, d = a.entri(m[1])
            if m[2] in v['files'][1:] and (d / m[2]).is_file():
                return self.berkas(d / m[2], csp="default-src 'none'; style-src 'unsafe-inline'; sandbox")
        elif (nama := jalur.strip('/') or 'index.html') in {p.name for p in ASET.iterdir()}:
            return self.berkas(ASET / nama, simpan='no-cache')
        self.json({'pesan': 'Tidak ditemukan.'}, 404)

    def do_POST(self):
        self.panjang = int(self.headers.get('Content-Length') or 0)
        if not self.sah(tulis=True):
            self.close_connection = True
            return self.json({'pesan': 'Permintaan ditolak.'}, 403)
        self.jalankan(self.kirim)

    def kirim(self):
        a, u = self.antrean, urlsplit(self.path)
        if u.path == '/api/unggah':
            try:
                return self.json({'id': a.terima(parse_qs(u.query).get('jalur', [''])[0], self.rfile, self.panjang)})
            except Salah:
                self.close_connection = True        # badan permintaan belum dibaca
                raise
        if self.panjang > POTONG:
            self.close_connection = True
            raise Salah('Permintaan terlalu besar.')
        d = json.loads(self.rfile.read(self.panjang) or b'{}')
        if u.path == '/api/unduh':
            f, nama = a.bungkus(set(d.get('ids', ())), d.get('hashes', ()))
            with f:
                panjang = f.seek(0, 2)
                f.seek(0)
                self.kepala(200, 'application/octet-stream', panjang, unduh=nama)
                shutil.copyfileobj(f, self.wfile, POTONG)
            return
        if u.path == '/api/mulai':
            a.mulai(d['gambar'], d['ocr'], d['baru'], d.get('ulangi', ()), d.get('ke', 'md'))
        elif u.path == '/api/berhenti':
            a.stop.set()
        elif u.path == '/api/hapus':
            a.hapus(d['ids'])
        elif u.path == '/api/buka':
            os.startfile(a.entri(d['hash'])[1] if d.get('hash') else mesin.HASIL)
        else:
            return self.json({'pesan': 'Tidak ditemukan.'}, 404)
        self.json(a.keadaan())


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False     # di Windows, True mengizinkan dua server di port yang sama


def main():
    mesin.set_base(Path(opsi('--basis', mesin.BASE)).resolve())     # --basis: folder data lain, untuk pengujian
    port, buka = int(opsi('--port', PORT)), '--tanpa-browser' not in sys.argv
    for p in range(port, port + 10):
        try:
            server = Server(('127.0.0.1', p), Tangan)
            break
        except OSError:
            if sudah_berjalan(p):
                return
    else:
        sys.exit(f'Port {port} sampai {port + 9} terpakai semua. Tutup program lain, lalu coba lagi.')
    logging.basicConfig(filename=CATATAN, encoding='utf-8', level=logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')
    if CATATAN.stat().st_size > 2_000_000:
        CATATAN.write_text('', encoding='utf-8')
    mesin.HASIL.mkdir(exist_ok=True)
    Tangan.antrean = Antrean()
    print(f'Konverter Dokumen berjalan di http://localhost:{p}\nBiarkan jendela ini terbuka. Tutup untuk berhenti.',
          flush=True)
    if buka:
        webbrowser.open(f'http://localhost:{p}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        Tangan.antrean.stop.set()
        if Tangan.antrean.kerja:
            Tangan.antrean.kerja.join(15)


if __name__ == '__main__':
    main()
