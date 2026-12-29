"""PDF -> DOCX dengan tampilan yang dipertahankan: huruf, warna, perataan, tabel, dan pembagian halaman.

Dasarnya pdf2docx. Yang ditambahkan di sini: header/footer sungguhan, judul yang dikenali Word,
dan ukuran tabel yang tidak memotong teks. Dijalankan sebagai proses terpisah oleh dokumen.py:
    python tata_pdf.py asal.pdf hasil.docx kemajuan.txt"""
import logging
import re
import sys
import warnings
from collections import Counter, defaultdict
from pathlib import Path

warnings.filterwarnings('ignore', category=FutureWarning)
if __name__ == '__main__':
    sys.modules['pymupdf.layout'] = None        # model tata letaknya lama dimuat dan tidak dipakai di sini
import pymupdf  # noqa: E402
from docx import Document  # noqa: E402
from docx.enum.section import WD_SECTION  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER  # noqa: E402
from docx.opc.constants import RELATIONSHIP_TYPE as RT  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Pt, RGBColor  # noqa: E402
from docx.text.paragraph import Paragraph  # noqa: E402

TEPI = 0.09             # bagian atas dan bawah halaman tempat header/footer dicari
MIN_RASIO_TEKS = 0.85   # di bawah ini hasilnya dianggap tidak lengkap
BUTIR = '•●○▪■◦‣·\uf0b7\uf0a7'
KOSONG = '\u200b\ufeff'
AWAL_BUTIR = re.compile(rf'^\s*([{BUTIR}]|[-–](?=[\s{KOSONG}])|\(?(?:\d{{1,3}}|[a-zA-Z]|[ivx]{{1,4}})[.)](?=[\s{KOSONG}]|$))')
DAFTAR_ISI = re.compile(r'^(.*?)\s*(?:\.\s?){5,}\s*(\d+|[ivxl]+)\s*$')


class TidakCocok(Exception):
    """PDF ini tidak bisa disalin tampilannya (hasil scan, atau teksnya banyak yang hilang)."""


def _pecah_baris(baris):
    """Pisahkan butir daftar, judul, dan baris daftar isi yang digabung pdf2docx menjadi satu paragraf."""
    tingkat = []
    for l in baris:
        if tingkat and tingkat[-1][-1].in_same_row(l):
            tingkat[-1].append(l)
        else:
            tingkat.append([l])

    def ciri(isi):
        span = [s for l in isi for s in l.spans if hasattr(s, 'size') and s.text.strip(KOSONG + ' ')]
        if not span:
            return None
        utama = max(span, key=lambda s: len(s.text))
        return round(utama.size, 1), all(s.flags & 16 for s in span) if not utama.flags & 16 or len(span) == 1 else bool(utama.flags & 16)

    hasil, lalu = [], None
    for isi in tingkat:
        teks, c = ''.join(l.text for l in isi), ciri(isi)
        baru = AWAL_BUTIR.match(teks) or lalu and (
            DAFTAR_ISI.match(lalu[0]) or lalu[1] and c and (abs(lalu[1][0] - c[0]) > 0.7 or lalu[1][1] != c[1] and lalu[2]))
        if hasil and not baru:
            hasil[-1] += isi
        else:
            hasil.append(list(isi))
        lalu = teks, c, len(hasil[-1]) == len(isi)          # beda tebal hanya memisah setelah satu baris (judul)
    return hasil


def _satukan_potongan(baris):
    """Satukan potongan bergaya sama. PDF LaTeX memecah tiap kata, dan spasi yang berdiri sendiri hilang di pdf2docx."""
    hasil = []
    for s in baris.get('spans', ()):
        lalu = hasil[-1] if hasil else None
        kosong = lalu and s.get('chars') and not ''.join(c['c'] for c in s['chars']).strip()
        if lalu and lalu.get('chars') and s.get('chars') and (kosong or all(lalu.get(k) == s.get(k) for k in ('font', 'size', 'flags', 'color'))):
            lalu['chars'] = list(lalu['chars']) + list(s['chars'])
            a, b = lalu['bbox'], s['bbox']
            lalu['bbox'] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
            if 'text' in lalu:
                lalu['text'] += s.get('text', '')
        else:
            hasil.append(s)
    baris['spans'] = hasil


def _satukan_kata(blok):
    """Baris rata kanan-kiri dengan jarak kata lebar terbaca sebagai banyak baris pendek (lalu dikira kolom)."""
    for b in blok:
        hasil = []
        for l in b.get('lines', ()):
            hasil.append([l])
            if len(hasil) > 1 and abs(hasil[-2][-1]['bbox'][1] - l['bbox'][1]) < 0.5 and l['bbox'][0] > hasil[-2][-1]['bbox'][2]:
                hasil[-2].append(hasil.pop()[0])
        baris = []
        for isi in hasil:
            jarak = [k['bbox'][0] - j['bbox'][2] for j, k in zip(isi, isi[1:])]
            tinggi = isi[0]['bbox'][3] - isi[0]['bbox'][1]
            if len(isi) > 2 and max(jarak) - min(jarak) < 0.6 and max(jarak) < tinggi * 3:
                for l in isi[1:]:
                    isi[0]['spans'] += l['spans']
                isi[0]['bbox'] = (isi[0]['bbox'][0], min(l['bbox'][1] for l in isi), isi[-1]['bbox'][2], max(l['bbox'][3] for l in isi))
                isi = isi[:1]
            baris += isi
        for l in baris:
            if l.get('spans'):
                _satukan_potongan(l)
        if 'lines' in b:
            b['lines'] = baris
    return blok


KOTAK = set()       # warna garis buatan, dan (warna, letak) isian kotaknya


def _bingkai_kotak(mentah):
    """Kotak berwarna tanpa garis tepi diberi garis sewarna, supaya terbaca sebagai satu tabel utuh."""
    garis = [s for s in mentah['shapes'] if 'start' in s]
    isi = [(pymupdf.Rect(s['bbox']), s['color']) for s in mentah['shapes'] if 'start' not in s and 'bbox' in s and 'uri' not in s]
    baris = [pymupdf.Rect(l['bbox']) for b in mentah['blocks'] for l in b.get('lines', ())]
    luas = mentah['width'] * mentah['height']
    for k, warna in isi:
        if warna in (None, 0xFFFFFF) or k.height < 14 or k.width < 60 or k.get_area() > luas * 0.5:
            continue
        dalam = [b for b in baris if k.contains((b.tl + b.br) / 2)]
        if not dalam or k.height < 1.25 * dalam[0].height or any(k is not o and o.get_area() < luas * 0.5 and (k + (-1, -1, 1, 1)).intersects(o) for o, _ in isi):
            continue
        kena = [s for s in garis if (k + (-1, -1, 1, 1)).intersects(pymupdf.Rect(*s['start'], *s['end']).normalize() + (-.1, -.1, .1, .1))]
        kiri = [s for s in kena if abs(s['start'][0] - s['end'][0]) < 0.1 and abs(s['start'][0] - k.x0) < 4]
        if len(kena) != len(kiri):
            continue                # sudah bagian dari tabel bergaris
        x0 = kiri[0]['start'][0] if kiri else k.x0
        KOTAK.update({warna ^ 1, (warna, round(k.y0), round(k.y1))})        # beda satu tingkat: pdf2docx melebur yang sewarna
        sudut = [((x0, k.y0), (k.x1, k.y0)), ((x0, k.y1), (k.x1, k.y1)), ((k.x1, k.y0), (k.x1, k.y1))]
        for awal, akhir in sudut + ([] if kiri else [((x0, k.y0), (x0, k.y1))]):
            mentah['shapes'].append({'type': -1, 'start': awal, 'end': akhir, 'width': 0.5, 'color': warna ^ 1})


def _butir_gambar(mentah, page):
    """Bulatan butir yang digambar (bukan diketik) diganti huruf, supaya daftarnya tetap daftar."""
    titik = [d['rect'] for d in page.get_drawings() if d.get('fill') and 1.5 < d['rect'].width < 7 and abs(d['rect'].width - d['rect'].height) < 0.6]
    if not titik or page.rotation:
        return
    baris = [l for b in mentah['blocks'] for l in b.get('lines', ()) if l['spans'] and l['spans'][0].get('chars')]
    ganti = []
    for k in titik:
        y = (k.y0 + k.y1) / 2
        dekat = [l for l in baris if l['bbox'][1] + 1 < y < l['bbox'][3] - 1 and 2 < l['bbox'][0] - k.x1 < 30]
        if len(dekat) != 1:
            continue
        l, s = dekat[0], dekat[0]['spans'][0]
        kotak = (k.x0, l['bbox'][1], k.x1, l['bbox'][3])
        sela = (k.x1, l['bbox'][1], l['bbox'][0], l['bbox'][3])
        huruf = [{'c': c, 'bbox': b, 'origin': (b[0], s['chars'][0]['origin'][1])} for c, b in (('•', kotak), (' ', sela))]
        l['spans'].insert(0, {**s, 'flags': 0, 'bbox': (k.x0, l['bbox'][1], l['bbox'][0], l['bbox'][3]), 'chars': huruf, 'origin': huruf[0]['origin']})
        l['bbox'] = (k.x0, *l['bbox'][1:])
        ganti.append(k + (-1, -1, 1, 1))
    for b in mentah['blocks']:
        if 'lines' in b and b['lines']:
            r = pymupdf.Rect(b['lines'][0]['bbox'])
            for l in b['lines'][1:]:
                r |= l['bbox']
            b['bbox'] = tuple(r)
    kecil = lambda x: x['bbox'][2] - x['bbox'][0] < 9 and any(g.contains(pymupdf.Rect(x['bbox']) + (0.8, 0.8, -0.8, -0.8)) for g in ganti)
    mentah['blocks'] = [b for b in mentah['blocks'] if 'lines' in b or not kecil(b)]
    mentah['shapes'] = [s for s in mentah.get('shapes', ()) if 'bbox' not in s or not kecil(s)]


def _tinggi_baris(tt):
    """Tinggi baris bawaan huruf menurut Word (dibagi ukuran hurufnya)."""
    h, o = tt['hhea'], tt['OS/2'] if 'OS/2' in tt else None
    tinggi = h.ascent - h.descent + h.lineGap
    if o and o.fsSelection & 128:
        tinggi = o.sTypoAscender - o.sTypoDescender + o.sTypoLineGap
    elif o:
        win = o.usWinAscent + o.usWinDescent
        tinggi = win + max(0, h.lineGap - (win - (h.ascent - h.descent)))
    return tinggi / tt['head'].unitsPerEm


def _pasang_perbaikan():
    from pdf2docx.common.share import RectType, TextAlignment
    from pdf2docx.font.Fonts import Fonts
    from pdf2docx.layout.Blocks import Blocks
    from pdf2docx.page.RawPageFitz import RawPageFitz
    from pdf2docx.shape.Shapes import Shapes
    from pdf2docx.text.Lines import Lines
    from pdf2docx.text.TextBlock import TextBlock
    if hasattr(Lines, 'asli'):
        return
    Lines.asli, spasi, datar = Lines.split_vertically_by_text, Blocks._parse_line_spacing, TextBlock.parse_horizontal_spacing
    teks, mentah = RawPageFitz._preprocess_text, RawPageFitz.extract_raw_dict
    Lines.split_vertically_by_text = lambda self, *a: [b for isi in Lines.asli(self, *a) for b in _pecah_baris(list(isi))]
    RawPageFitz._preprocess_text = lambda self, **k: _satukan_kata(teks(self, **k))

    def ekstrak(self, **k):
        d = mentah(self, **k)
        if d.get('blocks'):
            _butir_gambar(d, self.page_engine)
        if d.get('shapes'):
            _bingkai_kotak(d)
        return d
    RawPageFitz.extract_raw_dict = ekstrak

    def makna(self):
        arti(self)
        for s in self._instances:
            if s.color in KOTAK and s.bbox.height < 1.5 or s.color in KOTAK and s.bbox.width < 1.5:
                s._potential_type = RectType.BORDER.value
            elif (s.color, round(s.bbox.y0), round(s.bbox.y1)) in KOTAK:
                s._potential_type = RectType.SHADING.value
    asli_tinggi = Fonts.get_line_height_factor
    Fonts.get_line_height_factor = staticmethod(lambda tt: asli_tinggi(tt) if Fonts.is_cjk_font(tt) else _tinggi_baris(tt))
    arti, Shapes._parse_semantic_type = Shapes._parse_semantic_type, makna

    def buang_ganda(self, batas):
        """Baris yang bertumpuk hanya dibuang kalau teksnya memang ditulis dua kali. Pangkat dan indeks rumus tetap ada."""
        for grup in self.group(lambda a, b: a.get_main_bbox(b, threshold=batas)):
            if len(grup) > 1:
                urut = sorted(grup, key=lambda l: l.bbox.get_area())
                for n, l in enumerate(urut[:-1]):
                    if any(l.text.strip() == x.text.strip() and l.get_main_bbox(x, threshold=batas) for x in urut[n + 1:]):
                        l.update_bbox((0, 0, 0, 0))
        return self
    Blocks._remove_overlapped_lines = buang_ganda

    tepi = Counter()

    def semua_mendatar(self, *a):
        tepi.clear()                    # tepi kanan yang dipakai berulang oleh baris penuh
        for b in self._instances:
            if b.is_text_block and b.is_horizontal_text:
                tepi.update(round(r[-1].bbox[2]) for r in b.lines.group_by_physical_rows())
        seluruh(self, *a)
    seluruh, Blocks._parse_block_horizontal_spacing = Blocks._parse_block_horizontal_spacing, semua_mendatar

    def mendatar(self, bbox, *a):
        datar(self, bbox, *a)
        if not self.is_horizontal_text or self.lines.image_spans:
            return
        baris = self.lines.group_by_physical_rows()
        x0, x1 = [r[0].bbox[0] for r in baris], [r[-1].bbox[2] for r in baris]
        awal = ''.join(l.text for l in baris[0])
        if len(baris) == 1 and DAFTAR_ISI.match(awal):
            self.alignment, self.first_line_space = TextAlignment.LEFT, 0
            self.left_space, self.right_space, self.tab_stops = max(0, x0[0] - bbox[0]), 0, [x1[0] - x0[0]]
            return
        # daftar pendek (nama, NIM) atau baris judul: kata berikutnya masih muat tetapi tetap pindah baris, jadi disengaja
        tengah, ruang = self.alignment == TextAlignment.CENTER, bbox[2] - bbox[0]
        if len(baris) > 1 and self.alignment != TextAlignment.RIGHT and (tengah or max(x1) - min(x0) < 0.6 * ruang) and not AWAL_BUTIR.match(awal):
            def muat(n):
                b = baris[n + 1][0]
                teks = b.text.strip() or '-'
                kata = (b.bbox[2] - b.bbox[0]) * len(teks.split(' ')[0]) / len(teks)
                return (ruang - x1[n] + x0[n] if tengah else bbox[2] - x1[n]) > kata + 6
            putus = [muat(n) for n in range(len(baris) - 1)]
            if tengah and any(putus) or sum(putus) > 0.6 * len(putus):
                if not tengah:
                    putus = [True] * len(putus)
                    self.alignment, self.right_space = TextAlignment.LEFT, 0
                for l in self.lines:
                    l.line_break = 0
                for b, ya in zip(baris, putus):
                    b[-1].line_break = int(ya)
                return
        # tepi kiri isi butir: huruf pertama setelah tandanya
        butir = AWAL_BUTIR.match(awal)
        if butir:
            huruf = [c for l in baris[0] for s in l.spans for c in s.chars]
            isi = [c for c in huruf[butir.end():] if c.c.strip(KOSONG + ' \xa0')]
            if not isi or isi[0].bbox[0] - x0[0] > 60:
                butir = None
            else:
                x0 = [x0[0]] + (x0[1:] or [isi[0].bbox[0]])
        lurus = len(x0) > 1 and max(x0[1:]) - min(x0[1:]) < 1.5
        # rata kanan-kiri: semua baris kecuali yang terakhir penuh sampai tepi kanan yang sama
        penuh = len(baris) > 1 and max(x1[:-1]) - min(x1[:-1]) < 1.5 and x1[-1] < x1[0] + 1.5
        rata = penuh and (len(baris) > 2 or sum(tepi[round(x1[0]) + n] for n in (-1, 0, 1)) > 3)
        if lurus and abs(x0[0] - x0[1]) < 60 and (rata or butir):
            self.alignment, self.tab_stops = TextAlignment.JUSTIFY if rata else TextAlignment.LEFT, []
            self.first_line_space = x0[0] - x0[1]
            self.left_space, self.right_space = max(0, min(x0) - bbox[0]), max(0, bbox[2] - max(x1) - (0 if rata else 6)) if len(baris) > 1 else 0
            for l in self.lines:
                l.line_break = l.tab_stop = 0
    TextBlock.parse_horizontal_spacing = mendatar

    def jarak(self):
        spasi(self)
        sisa = 0                        # Word menaruh kelebihan jarak baris di bawah teks, jadi dikurangkan dari jarak berikutnya
        for b in self._instances:       # pdf2docx mengukur tinggi kotak teks, padahal yang tampak adalah jarak antarbaris
            if not b.is_text_block or not b.line_space_type or b.lines.image_spans or not b.is_horizontal_text:
                sisa = 0
                continue
            baris = b.lines.group_by_physical_rows()
            wajar = sum(max(s.line_height for l in r for s in l.spans) for r in baris) / len(baris)
            y0, y1 = (min(l.bbox[1] for l in baris[0]), max(l.bbox[3] for l in baris[0]))
            langkah = (b.bbox[3] - y1) / (len(baris) - 1) if len(baris) > 1 else wajar
            if wajar > 0 and langkah > wajar * 0.5:
                b.line_space = langkah / wajar
                b.before_space = max(0, b.before_space + y1 - y0 - min(wajar, langkah) - sisa)
                sisa = max(0, langkah - wajar)
            else:
                sisa = 0
    Blocks._parse_line_spacing = jarak


def _kata(teks):
    return len(re.findall(r'\w', teks))


def _baris_tepi(page):
    t = page.rect.height
    for b in page.get_text('dict')['blocks']:
        for l in b.get('lines', ()):
            teks = ''.join(s['text'] for s in l['spans']).strip()
            if teks and l['dir'][0] > 0.99:
                y0, y1 = l['bbox'][1], l['bbox'][3]
                if y1 < t * TEPI or y0 > t * (1 - TEPI):
                    yield 'atas' if y1 < t * TEPI else 'bawah', teks, l


def _lepas_kop(doc):
    """Cabut baris yang berulang di tepi halaman. Hasil: {'atas'|'bawah': {halaman: [baris, ...]}}"""
    batas = max(3, doc.page_count * 0.4)
    semua = [(p.number, *x) for p in doc for x in _baris_tepi(p)]
    pola = lambda sisi, teks, l: (sisi, re.sub(r'\d+', '#', teks), round(l['bbox'][1] / 6))
    banyak = Counter(pola(*x[1:]) for x in {(n, s, t): (n, s, t, l) for n, s, t, l in semua}.values())
    # gambar yang melewati baris itu akan menutupi header/footer Word, jadi barisnya dibiarkan di isi halaman
    # (kecuali gambar kop yang berulang, karena itu dipindah ke header)
    info = [[(i['digest'], pymupdf.Rect(i['bbox'])) for i in p.get_image_info(hashes=True)] for p in doc]
    ulang = Counter(k for i in info for k in {k for k, _ in i})
    gambar = [[r for k, r in i if ulang[k] < batas] for i in info]
    tertutup = {sisi for n, sisi, _, l in semua if any(g.intersects(pymupdf.Rect(l['bbox'])) for g in gambar[n])}
    hasil = {'atas': defaultdict(list), 'bawah': defaultdict(list)}
    for n, sisi, teks, l in semua:
        if sisi not in tertutup and banyak[pola(sisi, teks, l)] >= batas:
            hasil[sisi][n].append((teks, l))
            doc[n].add_redact_annot(pymupdf.Rect(l['bbox']) + (0, 0.5, 0, -0.5))
    for n in {*hasil['atas'], *hasil['bawah']}:
        doc[n].apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    return hasil


def _nama_huruf(nama):
    nama = nama.split('+')[-1]
    for k, v in (('TimesNewRoman', 'Times New Roman'), ('Arial', 'Arial'), ('Helvetica', 'Arial'), ('CourierNew', 'Courier New'),
                 ('Times', 'Times New Roman'), ('Courier', 'Courier New')):
        if nama.replace(' ', '').startswith(k):
            return v
    return re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', re.split(r'[-,]', nama)[0].removesuffix('MT').removesuffix('PS'))


def _isi_kop(kop, bagian, baris, urutan, doc):
    """Tulis satu header/footer. Angka ke-`urutan` di dalamnya menjadi nomor halaman otomatis."""
    ke = -1
    kiri, lebar = bagian.left_margin.pt, bagian.page_width.pt
    kanan = lebar - bagian.right_margin.pt
    tingkat = []
    for teks, l in sorted(baris, key=lambda b: (b[1]['bbox'][1], b[1]['bbox'][0])):
        if tingkat and abs(tingkat[-1][0][1]['bbox'][1] - l['bbox'][1]) < 4:
            tingkat[-1].append((teks, l))
        else:
            tingkat.append([(teks, l)])
    for n, isi in enumerate(tingkat):
        p = kop.paragraphs[0] if n == 0 else kop.add_paragraph()
        p.style = doc.styles['Normal']
        p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
        isi.sort(key=lambda b: b[1]['bbox'][0])
        p.paragraph_format.left_indent = Pt(round(min(isi[0][1]['bbox'][0] - kiri, 0), 1))
        for teks, l in isi:
            x0, x1 = l['bbox'][0], l['bbox'][2]
            if abs((x0 + x1) / 2 - lebar / 2) < 12:
                letak, jenis = lebar / 2 - kiri, WD_TAB_ALIGNMENT.CENTER
            elif x0 > lebar / 2:
                letak, jenis = max(x1, kanan) - kiri if abs(x1 - kanan) < 12 else x1 - kiri, WD_TAB_ALIGNMENT.RIGHT
            else:
                letak, jenis = x0 - kiri, WD_TAB_ALIGNMENT.LEFT
            if letak > 1:
                p.paragraph_format.tab_stops.add_tab_stop(Pt(letak), jenis)
                p.add_run('\t')
            s = max(l['spans'], key=lambda s: len(s['text']))
            for potong in re.split(r'(\d+)', teks):
                if not potong:
                    continue
                ke += potong.isdigit()
                r = p.add_run('' if potong.isdigit() and ke == urutan else potong)
                if not r.text:
                    for jenis_f in ('begin', None, 'end'):
                        e = OxmlElement('w:fldChar' if jenis_f else 'w:instrText')
                        if jenis_f:
                            e.set(qn('w:fldCharType'), jenis_f)
                        else:
                            e.text = 'PAGE'
                        r._r.append(e)
                r.font.name, r.font.size = _nama_huruf(s['font']), Pt(round(s['size'] * 2) / 2)
                r.font.bold, r.font.italic = bool(s['flags'] & 16), bool(s['flags'] & 2)
                r.font.color.rgb = RGBColor.from_string(f"{s['color']:06X}")


def _susun(baris):
    return sorted(baris, key=lambda b: (round(b[1]['bbox'][1] / 4), b[1]['bbox'][0]))


def _angka(baris):
    return [int(a) for t, _ in _susun(baris) for a in re.findall(r'\d+', t)]


def _gambar_kop(d, halaman, total):
    """Gambar yang sama di banyak halaman (kop surat, logo) dicabut dari isi. Hasil: {halaman: [anchor, ...]}"""
    semua, ke = [], 0
    for e in d.element.body:
        for a in e.iter(qn('wp:anchor')):
            pos = [x.text for x in a.iter(qn('wp:posOffset'))]
            blip = next(a.iter(qn('a:blip')), None)
            if blip is not None and ke < len(halaman):
                semua.append((halaman[ke], a, (blip.get(qn('r:embed')), *pos)))
        ke += sum(1 for _ in e.iter(qn('w:sectPr')))
    banyak = Counter(k for _, k in {(h, k) for h, _, k in semua})
    hasil = defaultdict(list)
    for h, a, k in semua:
        if banyak[k] >= max(3, total * 0.4):
            hasil[h].append((k, a))
            a.getparent().getparent().remove(a.getparent())
    return hasil


def _pasang_kop(d, kop, halaman, doc):
    gambar = _gambar_kop(d, halaman, doc.page_count)
    urutan, sisi_nomor, naik = None, None, 0
    for sisi in ('atas', 'bawah'):      # angka mana yang nomor halaman: yang naik satu di halaman berikutnya
        isi = kop[sisi]
        for k in range(max((len(_angka(b)) for b in isi.values()), default=0)):
            nilai = {n: a[k] for n, b in isi.items() if len(a := _angka(b)) > k}
            cocok = sum(nilai.get(n + 1) == v + 1 for n, v in nilai.items())
            if cocok > naik and cocok >= max(2, len(nilai) * 0.7):
                urutan, sisi_nomor, naik = k, sisi, cocok
    for sisi in ('atas', 'bawah'):
        lalu, nomor = None, None
        for i, (bagian, n) in enumerate(zip(d.sections, halaman)):
            isi, gbr = kop[sisi].get(n, []), gambar.get(n, []) if sisi == 'atas' else []
            k = urutan if sisi == sisi_nomor and isi else None
            tanda = [re.sub(r'\d+', '#', t) if k is not None else t for t, _ in _susun(isi)], [g[0] for g in gbr]
            tempat = bagian.header if sisi == 'atas' else bagian.footer
            if tanda != lalu and (lalu or isi or gbr):
                tempat.is_linked_to_previous = False
                if isi:
                    _isi_kop(tempat, bagian, isi, k, d)
                if gbr and not isi:     # paragraf header yang tinggi akan mendorong isi halaman ke bawah
                    f = tempat.paragraphs[0].paragraph_format
                    f.space_before, f.space_after, f.line_spacing = Pt(0), Pt(0), Pt(1)
                for (rid, *_), a in gbr:
                    r = tempat.paragraphs[0].add_run()
                    baru = tempat.part.relate_to(d.part.related_parts[rid], RT.IMAGE)
                    for x in a.iter(qn('a:blip')):
                        x.set(qn('r:embed'), baru)
                    w = OxmlElement('w:drawing')
                    w.append(a)
                    r._r.append(w)
            lalu = tanda
            if sisi == sisi_nomor and (i == 0 or halaman[i - 1] != n):
                a = _angka(isi)
                nilai = a[k] if k is not None and len(a) > k else None
                harap = nomor + 1 if nomor is not None else n + 1
                if nilai is not None and nilai != harap:
                    pg = OxmlElement('w:pgNumType')
                    pg.set(qn('w:start'), str(nilai))
                    s = bagian._sectPr
                    s.insert(list(s).index(s.find(qn('w:pgMar'))) + 1, pg)
                nomor = nilai if nilai is not None else harap
            if isi:
                y0, y1 = min(l['bbox'][1] for _, l in isi), max(l['bbox'][3] for _, l in isi)
                if sisi == 'atas':
                    bagian.header_distance = Pt(max(0, y0))
                else:
                    bagian.footer_distance = Pt(max(0, doc[n].rect.height - y1))
            elif gbr:
                bagian.header_distance = Pt(0)


def _rapikan_tabel(d):
    for e in d.element.body.iter(qn('w:tcBorders'), qn('w:tcMar')):
        for lama, baru in (('w:start', 'w:left'), ('w:end', 'w:right')):
            for x in e.findall(qn(lama)):
                x.tag = qn(baru)
        urut = [qn('w:' + s) for s in ('top', 'left', 'bottom', 'right')]
        e[:] = sorted(e, key=lambda x: urut.index(x.tag) if x.tag in urut else 9)
        for x in e:
            if x.get(qn('w:color')):
                x.set(qn('w:color'), x.get(qn('w:color')).lstrip('#').upper())
            if x.get(qn('w:sz')):
                x.set(qn('w:sz'), str(max(2, round(float(x.get(qn('w:sz')))))))
    for e in d.element.body.iter(qn('w:shd')):
        e.set(qn('w:val'), e.get(qn('w:val')) or 'clear')
        e.set(qn('w:color'), 'auto')
    for e in d.element.body.iter(qn('w:trHeight')):
        e.set(qn('w:hRule'), 'atLeast')         # tinggi pasti memotong teks kalau hurufnya sedikit berbeda
    lebar_hal = d.sections[0].page_width.twips
    for t in d.element.body.iter(qn('w:tbl')):
        ind = t.tblPr.find(qn('w:tblInd'))
        if ind is not None:
            ind.set(qn('w:w'), str(round(float(ind.get(qn('w:w'))))))
        kisi = t.tblGrid.findall(qn('w:gridCol'))
        baris = [r.findall(qn('w:tc')) for r in t.findall(qn('w:tr'))]
        garis = any(b is not None and len(b) for b in t.iter(qn('w:tcBorders')))
        penuh = next((r for r in baris if len(r) == len(kisi) and not any(c.tcPr is not None and c.tcPr.find(qn('w:gridSpan')) is not None for c in r)), None)
        if penuh and all(c.tcPr is not None and c.tcPr.find(qn('w:tcW')) is not None for c in penuh):
            lebar = [int(float(c.tcPr.find(qn('w:tcW')).get(qn('w:w')))) for c in penuh]
            if not garis and not any(True for _ in t.iter(qn('w:shd'))) and sum(lebar) < lebar_hal * 0.85:     # lebarnya pas dengan teks, jadi beri kelonggaran
                for r in baris:
                    w = r[-1].tcPr.find(qn('w:tcW')) if len(r) and r[-1].tcPr is not None else None
                    if w is not None:
                        w.set(qn('w:w'), str(int(float(w.get(qn('w:w')))) + 240))
                lebar[-1] += 240
            for k, w in zip(kisi, lebar):
                k.set(qn('w:w'), str(w))
    for s in d.sections:            # kolom terakhir juga dibuat pas dengan teksnya
        kolom = s._sectPr.findall(f"{qn('w:cols')}/{qn('w:col')}")
        if len(kolom) > 1 and s.right_margin.pt > 30:
            s.right_margin -= Pt(12)
            kolom[-1].set(qn('w:w'), str(int(float(kolom[-1].get(qn('w:w')))) + 240))


def _gantung(p):
    """Butir daftar: tanda di kiri, teksnya rata di belakang tanda itu."""
    f, m = p.paragraph_format, AWAL_BUTIR.match(p.text)
    if any(e.getparent().tag == qn('w:r') for e in p._p.iter(qn('w:tab'))):
        return
    sela = '\t' if f.first_line_indent and f.first_line_indent < 0 else ' '
    sisa = m.end()              # ganti jarak setelah tanda dengan tab, di run mana pun batasnya jatuh
    for r in p.runs:
        isi = r.text
        if sisa >= len(isi) and not (sisa == len(isi) and r is p.runs[-1]):
            sisa -= len(isi)
            continue
        r.text = isi[:sisa] + sela + isi[sisa:].lstrip(' \xa0' + KOSONG)
        kosong = not r.text[sisa + 1:]
        for s in p.runs[[x._r for x in p.runs].index(r._r) + 1:]:
            if not kosong:
                break
            s.text = s.text.lstrip(' \xa0' + KOSONG)
            kosong = not s.text
        break


def _rapikan_paragraf(d):

    huruf = Counter()
    for r in d.element.body.iter(qn('w:r')):
        sz = r.find(f"{qn('w:rPr')}/{qn('w:sz')}")
        if sz is not None:
            huruf[int(sz.get(qn('w:val')))] += sum(len(t.text or '') for t in r.findall(qn('w:t')))
    isi = huruf.most_common(1)[0][0] if huruf else 22
    calon = []
    for e in d.element.body.iter(qn('w:p')):
        p = Paragraph(e, d)
        run = [r for r in p.runs if r.text.strip()]
        if not run:
            continue
        teks = p.text.strip()
        if AWAL_BUTIR.match(teks):
            _gantung(p)
        elif (m := DAFTAR_ISI.match(teks)) and len(p.paragraph_format.tab_stops):
            f = p.paragraph_format
            kanan = max(s.position for s in f.tab_stops)
            for r in run[1:]:
                r.text = ''
            run[0].text = f'{m[1].strip(KOSONG)}\t{m[2]}'
            f.tab_stops.clear_all()
            f.tab_stops.add_tab_stop(kanan, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        sz = {r.font.size.pt * 2 for r in run if r.font.size}
        if sz and min(sz) >= isi * 1.08 and len(teks) <= 200 and (all(r.font.bold for r in run) or min(sz) >= isi * 1.25):
            calon.append((max(sz), p))
    tingkat = {s: min(n, 4) for n, s in enumerate(sorted({s for s, _ in calon}, reverse=True), 1)}
    for s, p in calon:
        p.style = d.styles[f'Heading {tingkat[s]}']
        p.paragraph_format.keep_with_next = True


def ubah(asal, tujuan, maju=lambda n, total: None):
    from pdf2docx import Converter
    logging.getLogger().setLevel(logging.WARNING)
    doc = pymupdf.open(str(asal))
    if doc.needs_pass:
        raise ValueError('PDF ini dikunci kata sandi. Buka kuncinya dulu, lalu coba lagi.')
    total = doc.page_count
    huruf_asal = [_kata(p.get_text()) for p in doc]
    if not sum(huruf_asal) or sum(n < 30 and bool(p.get_images()) for n, p in zip(huruf_asal, doc)) > total / 2:
        raise TidakCocok('hampir semua halamannya berupa gambar')
    maju(0, total)
    kop = _lepas_kop(doc)
    data = doc.tobytes(garbage=1) if kop['atas'] or kop['bawah'] else Path(asal).read_bytes()
    _pasang_perbaikan()
    cv = Converter(stream=data)
    atur = {**cv.default_settings, 'raw_exceptions': True}
    cv.load_pages(0, None, None).parse_document(**atur)
    for n, hal in enumerate(cv.pages, 1):
        try:
            hal.parse(**atur)
        except Exception as e:
            raise TidakCocok(f'halaman {n}: {type(e).__name__}: {e}') from None
        maju(n, total)
    try:
        cv.make_docx(str(tujuan), **atur)
    except Exception as e:
        raise TidakCocok(f'{type(e).__name__}: {e}') from None
    d = Document(str(tujuan))
    halaman, n = [], -1
    for i, s in enumerate(d.sections):
        n += i == 0 or s.start_type == WD_SECTION.NEW_PAGE
        halaman.append(n)
    if n + 1 != total:
        logging.warning('jumlah bagian %s, halaman %s', n + 1, total)
        halaman = [min(h, total - 1) for h in halaman]
    for s, h in zip(d.sections, halaman):
        bawah = kop['bawah'].get(h)
        ruang = doc[h].rect.height - min(l['bbox'][1] for _, l in bawah) + 4 if bawah else 18
        # tiap halaman diakhiri pemisah, jadi ruang bawahnya boleh dipakai kalau teks sedikit lebih panjang
        s.bottom_margin = Pt(min(s.bottom_margin.pt, ruang))
    _rapikan_tabel(d)
    _rapikan_paragraf(d)
    _pasang_kop(d, kop, halaman, doc)
    d.core_properties.author = d.core_properties.comments = ''
    d.core_properties.title = (doc.metadata or {}).get('title') or ''
    d.save(str(tujuan))
    jadi = sum(_kata(t.text or '') for t in d.element.body.iter(qn('w:t')))
    jadi += sum(_kata(t) for sisi in kop.values() for bs in sisi.values() for t, _ in bs)
    if jadi < sum(huruf_asal) * MIN_RASIO_TEKS:
        raise TidakCocok(f'hanya {jadi} dari {sum(huruf_asal)} huruf tertangkap')


if __name__ == '__main__':
    catatan = Path(sys.argv[3])
    try:
        ubah(sys.argv[1], sys.argv[2], lambda n, total: catatan.write_text(f'{n} {total}'))
    except TidakCocok as e:
        print(e, file=sys.stderr)
        sys.exit(3)
    except ValueError as e:
        sys.stdout.buffer.write(str(e).encode())
        sys.exit(4)
