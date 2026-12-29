"""Membawa tampilan dokumen (huruf, ukuran, warna, perataan, jarak, sel tabel, ukuran halaman) melewati Pandoc.

Pandoc hanya membawa susunan isi. Karena itu tiap potongan teks di file asal diberi tanda berupa huruf
privat Unicode yang menunjuk ke daftar gaya. Tanda itu ikut terbaca sebagai teks biasa, lalu di format
tujuan diganti dengan gayanya: `tandai()` sebelum Pandoc, `terapkan()` dan `susun()` sesudahnya."""
import copy
import json
import posixpath
import re
import zipfile
from collections import Counter

from lxml import etree

ANGKA = {ord(str(n)): 0xEEB0 + n for n in range(10)}
BALIK = {0xEEB0 + n: str(n) for n in range(10)}
PARAGRAF, HURUF, SEL, TUTUP = '\ueea1', '\ueea3', '\ueea5', '\ueea4'
TANDA = re.compile('([\ueea1\ueea3\ueea5])([\ueeb0-\ueeb9]+)\ueea2|\ueea4')
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
XML_AMAN = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
WARNA = {'black': '000000', 'white': 'FFFFFF', 'red': 'FF0000', 'green': '008000', 'blue': '0000FF', 'yellow': 'FFFF00',
         'gray': '808080', 'grey': '808080', 'silver': 'C0C0C0', 'maroon': '800000', 'navy': '000080', 'teal': '008080',
         'purple': '800080', 'orange': 'FFA500', 'olive': '808000', 'lime': '00FF00', 'aqua': '00FFFF', 'cyan': '00FFFF',
         'fuchsia': 'FF00FF', 'magenta': 'FF00FF', 'pink': 'FFC0CB', 'brown': 'A52A2A', 'gold': 'FFD700', 'darkgreen': '006400',
         'darkblue': '00008B', 'darkred': '8B0000', 'lightgray': 'D3D3D3', 'lightgrey': 'D3D3D3', 'darkgray': 'A9A9A9'}
SOROT = {'yellow': 'FFFF00', 'green': '00FF00', 'cyan': '00FFFF', 'magenta': 'FF00FF', 'blue': '0000FF', 'red': 'FF0000',
         'darkBlue': '000080', 'darkCyan': '008080', 'darkGreen': '008000', 'darkMagenta': '800080', 'darkRed': '800000',
         'darkYellow': '808000', 'darkGray': '808080', 'lightGray': 'C0C0C0', 'black': '000000', 'white': 'FFFFFF'}
SISI = ('atas', 'kanan', 'bawah', 'kiri')


class Gaya:
    """Daftar gaya yang dipakai satu dokumen."""

    def __init__(self):
        self.daftar, self.nomor, self.banyak, self.halaman, self.tepi = [], {}, Counter(), {}, {}

    def tanda(self, jenis, isi):
        isi = {k: v for k, v in isi.items() if v is not None}
        for k, boleh in (('rata', ('left', 'right', 'center', 'justify')), ('tegak', ('top', 'center', 'bottom'))):
            if isi.get(k) not in (None, *boleh):
                del isi[k]              # nilainya berasal dari file asing dan ikut ditulis ke CSS
        kunci = json.dumps([jenis, isi], sort_keys=True)
        if kunci not in self.nomor:
            self.nomor[kunci] = len(self.daftar)
            self.daftar.append(isi)
        return jenis + str(self.nomor[kunci]).translate(ANGKA) + '\ueea2'

    def __bool__(self):
        return any(self.daftar)

    def dasar(self):
        """Huruf yang paling banyak dipakai, menjadi bawaan dokumen tujuan."""
        hasil = {}
        for k in ('huruf', 'besar', 'warna'):
            c = Counter()
            for n, isi in enumerate(self.daftar):
                if k in isi:
                    c[isi[k]] += self.banyak[n]
            if c:
                hasil[k] = c.most_common(1)[0][0]
        return hasil


def _nomor(m):
    return int(m[2].translate(BALIK))


def tanpa_tanda(teks):
    return TANDA.sub('', teks)


def _angka(v, bawaan=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return bawaan


# ---------------------------------------------------------------- menandai file asal

def tandai(jenis, asal, tujuan):
    """Tulis salinan `asal` yang sudah ditandai. Hasilnya Gaya, atau None kalau tidak ada yang bisa dibawa."""
    g = Gaya()
    {'docx': _docx, 'odt': _odt, 'epub': _epub, 'rtf': _rtf}[jenis](asal, tujuan, g)
    return g if g else None


def _salin_zip(asal, tujuan, ganti):
    with zipfile.ZipFile(asal) as z, zipfile.ZipFile(tujuan, 'w', zipfile.ZIP_DEFLATED) as t:
        for i in z.infolist():
            t.writestr(i, ganti[i.filename] if i.filename in ganti else z.read(i),
                       zipfile.ZIP_STORED if i.filename == 'mimetype' else zipfile.ZIP_DEFLATED)


def _w(e, *jalur):
    for j in jalur:
        if e is None:
            return None
        e = e.find(f'{{{W}}}{j}')
    return e


def _wa(e, nama):
    return None if e is None else e.get(f'{{{W}}}{nama}')


def _nyala(e):
    return None if e is None else _wa(e, 'val') not in ('0', 'false', 'off', 'none')


def _warna_w(e, nama='val'):
    v = _wa(e, nama)
    return v.upper() if v and re.fullmatch('[0-9A-Fa-f]{6}', v) else None


def _docx(asal, tujuan, g):
    with zipfile.ZipFile(asal) as z:
        ada = set(z.namelist())
        utama = 'word/document.xml'
        if utama not in ada:
            r = etree.fromstring(z.read('_rels/.rels'), XML_AMAN)
            utama = next(x.get('Target').lstrip('/') for x in r if x.get('Type', '').endswith('/officeDocument'))
        akar = etree.fromstring(z.read(utama), XML_AMAN)
        baca = lambda n: etree.fromstring(z.read(n), XML_AMAN) if n in ada else None
        gaya, tema = baca('word/styles.xml'), baca('word/theme/theme1.xml')
    huruf_tema = {}
    if tema is not None:
        a = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
        for k, n in (('major', 'majorFont'), ('minor', 'minorFont')):
            f = tema.find(f'.//{a}{n}/{a}latin')
            huruf_tema[k] = f.get('typeface') if f is not None else None

    def rpr(e):
        if e is None:
            return {}
        f, h = _w(e, 'rFonts'), {}
        if f is not None:
            t = _wa(f, 'asciiTheme')
            h['huruf'] = huruf_tema.get(t[:5]) if t else _wa(f, 'ascii') or _wa(f, 'hAnsi')
        if (b := _angka(_wa(_w(e, 'sz'), 'val'))) is not None:
            h['besar'] = b / 2
        if (c := _w(e, 'color')) is not None:
            h['warna'] = _warna_w(c) or '000000'
        if (s := _w(e, 'shd')) is not None:
            h['sorot'] = _warna_w(s, 'fill')
        if (s := _w(e, 'highlight')) is not None:
            h['sorot'] = SOROT.get(_wa(s, 'val'))
        for k, n in (('tebal', 'b'), ('miring', 'i')):
            if _w(e, n) is not None:
                h[k] = _nyala(_w(e, n))
        return {k: v for k, v in h.items() if v is not None or k == 'sorot'}

    def ppr(e):
        h = {}
        if e is None:
            return h
        if (j := _wa(_w(e, 'jc'), 'val')):
            h['rata'] = {'both': 'justify', 'distribute': 'justify', 'end': 'right', 'start': 'left'}.get(j, j)
        i = _w(e, 'ind')
        if i is not None:
            for k, ns in (('kiri', ('left', 'start')), ('kanan', ('right', 'end'))):
                v = next((x for n in ns if (x := _angka(_wa(i, n))) is not None), None)
                if v is not None:
                    h[k] = v / 20
            if (v := _angka(_wa(i, 'hanging'))) is not None:
                h['awal'] = -v / 20
            elif (v := _angka(_wa(i, 'firstLine'))) is not None:
                h['awal'] = v / 20
        s = _w(e, 'spacing')
        if s is not None:
            for k, n in (('atas', 'before'), ('bawah', 'after')):
                if (v := _angka(_wa(s, n))) is not None and _wa(s, n + 'Autospacing') not in ('1', 'true'):
                    h[k] = v / 20
            if (v := _angka(_wa(s, 'line'))) is not None:
                aturan = _wa(s, 'lineRule') or 'auto'
                h.update({'baris': v / 240, 'pas': None} if aturan == 'auto' else {'pas': v / 20, 'baris': None} if aturan == 'exact' else {})
        if (s := _w(e, 'shd')) is not None:
            h['latar'] = _warna_w(s, 'fill')
        if _w(e, 'pageBreakBefore') is not None:
            h['halaman'] = _nyala(_w(e, 'pageBreakBefore')) or None
        if _w(e, 'contextualSpacing') is not None:
            h['rapat'] = _nyala(_w(e, 'contextualSpacing'))
        if (n := _w(e, 'numPr')) is not None:
            h['butir'] = _wa(_w(n, 'numId'), 'val') not in (None, '0')
        return h

    def garis(e):
        h = {}
        for nama, ns in (('atas', 'top'), ('bawah', 'bottom'), ('kiri', 'left start'), ('kanan', 'right end'), ('datar', 'insideH'), ('tegak', 'insideV')):
            b = next((x for n in ns.split() if (x := _w(e, n)) is not None), None) if e is not None else None
            if b is not None:
                h[nama] = [0, ''] if _wa(b, 'val') in ('nil', 'none') else [max(0.25, _angka(_wa(b, 'sz'), 4) / 8), _warna_w(b) or '000000']
        return h

    semua, awal = {}, {}
    dr, dp = {}, {}
    if gaya is not None:
        dr, dp = rpr(_w(gaya, 'docDefaults', 'rPrDefault', 'rPr')), ppr(_w(gaya, 'docDefaults', 'pPrDefault', 'pPr'))
        for s in gaya.iter(f'{{{W}}}style'):
            semua[_wa(s, 'styleId')] = s
            if _wa(s, 'default') in ('1', 'true'):
                awal[_wa(s, 'type')] = _wa(s, 'styleId')
    dr = {'huruf': 'Times New Roman', 'besar': 10, 'warna': '000000', **dr}
    simpan = {}

    def rantai(sid, baca, bagian, kunci):
        if (sid, kunci) not in simpan:
            urut, lihat = [], set()
            while sid in semua and sid not in lihat:
                lihat.add(sid)
                urut.append(semua[sid])
                sid = _wa(_w(semua[sid], 'basedOn'), 'val')
            h = {}
            for s in reversed(urut):
                h.update(baca(_w(s, *bagian)))
            simpan[urut and _wa(urut[0], 'styleId') or sid, kunci] = h
            return h
        return simpan[sid, kunci]

    def tepi(e):
        h = {}
        for k, ns in zip(SISI, ('top', 'right end', 'bottom', 'left start')) if e is not None else ():
            v = next((v for n in ns.split() if (v := _angka(_wa(_w(e, n), 'w'))) is not None), None)
            if v is not None:
                h[k] = v / 20
        return h

    def tabel(t):
        """Isian, garis, dan gaya huruf tiap sel, termasuk dari gaya tabelnya."""
        tp = _w(t, 'tblPr')
        s = semua.get(_wa(_w(tp, 'tblStyle'), 'val'))
        kondisi, urut = {}, []
        while s is not None and s not in urut:
            urut.append(s)
            s = semua.get(_wa(_w(s, 'basedOn'), 'val'))
        umum, pt = {}, {}
        kisi = [_angka(_wa(c, 'w'), 0) / 20 for c in t.iterfind(f'{{{W}}}tblGrid/{{{W}}}gridCol')]
        for s in reversed(urut):
            pt.update(ppr(_w(s, 'pPr')))
            umum.update(garis(_w(s, 'tblPr', 'tblBorders')))
            for k in s.iter(f'{{{W}}}tblStylePr'):
                kondisi[_wa(k, 'type')] = k
        umum.update(garis(_w(tp, 'tblBorders')))
        isian = {}
        for x in [_w(s, 'tblPr') for s in reversed(urut)] + [tp]:
            isian.update(tepi(_w(x, 'tblCellMar')))
        lihat = _w(tp, 'tblLook')
        bendera = int(_wa(lihat, 'val') or '0', 16) if lihat is not None and re.fullmatch('[0-9A-Fa-f]+', _wa(lihat, 'val') or '0') else 0
        nyala = lambda n, bit: (_wa(lihat, n) in ('1', 'true')) if _wa(lihat, n) is not None else bool(bendera & bit)
        baris = t.findall(f'{{{W}}}tr')
        for y, tr in enumerate(baris):
            kolom = tr.findall(f'{{{W}}}tc')
            letak = 0
            for x, tc in enumerate(kolom):
                rentang = int(_angka(_wa(_w(tc, 'tcPr', 'gridSpan'), 'val'), 1))
                lebar = kisi[letak] if rentang == 1 and letak < len(kisi) and kisi[letak] else None
                letak += rentang
                pakai = []
                if not nyala('noHBand', 0x200):
                    pakai.append('band1Horz' if (y - nyala('firstRow', 0x20)) % 2 == 0 else 'band2Horz')
                if nyala('firstColumn', 0x80) and x == 0:
                    pakai.append('firstCol')
                if nyala('lastRow', 0x40) and y == len(baris) - 1:
                    pakai.append('lastRow')
                if nyala('firstRow', 0x20) and y == 0:
                    pakai.append('firstRow')
                latar, r, gs = None, {}, {}
                for k in pakai:
                    if (k := kondisi.get(k)) is not None:
                        latar = _warna_w(_w(k, 'tcPr', 'shd'), 'fill') or latar
                        r.update(rpr(_w(k, 'rPr')))
                        gs.update(garis(_w(k, 'tcPr', 'tcBorders')))
                pr = _w(tc, 'tcPr')
                if _w(pr, 'shd') is not None:
                    latar = _warna_w(_w(pr, 'shd'), 'fill')
                gs.update(garis(_w(pr, 'tcBorders')))
                sisi = {'atas': umum.get('atas' if y == 0 else 'datar'), 'bawah': umum.get('bawah' if y == len(baris) - 1 else 'datar'),
                        'kiri': umum.get('kiri' if x == 0 else 'tegak'), 'kanan': umum.get('kanan' if x == len(kolom) - 1 else 'tegak')}
                sisi.update({k: v for k, v in gs.items() if k in SISI})
                yield tc, {'latar': latar, 'garis': {k: sisi[k] or [0, ''] for k in SISI}, 'tegak': _wa(_w(pr, 'vAlign'), 'val'), 'lebar': lebar,
                           'isi': [m[k] for k in SISI] if (m := {'atas': 0, 'kanan': 5.4, 'bawah': 0, 'kiri': 5.4, **isian, **tepi(_w(pr, 'tcMar'))}) else None}, r, pt

    _kolom_ke_tabel(akar)
    huruf_sel, sel_p, par_sel = {}, {}, {}
    for t in akar.iter(f'{{{W}}}tbl'):
        for tc, isi, r, pt in tabel(t):
            ps = tc.findall(f'{{{W}}}p')
            if ps:
                sel_p[ps[0]] = isi
            for p in ps:
                huruf_sel[p], par_sel[p] = r, pt
    pisah, semua_bagian = False, list(akar.iter(f'{{{W}}}sectPr'))
    for p in akar.iter(f'{{{W}}}p'):
        pp = _w(p, 'pPr')
        sid = _wa(_w(pp, 'pStyle'), 'val') or awal.get('paragraph')
        ps = {**dp, **par_sel.get(p, {}), **rantai(sid, ppr, ('pPr',), 'p'), **ppr(pp)}
        dasar = {**dr, **huruf_sel.get(p, {}), **rantai(sid, rpr, ('rPr',), 'r')}
        nama = (_wa(_w(semua.get(sid), 'name'), 'val') or '').lower()
        judul = nama.startswith('heading') or nama in ('title', 'subtitle')
        if ps.pop('rapat', None):       # jarak antarparagraf bergaya sama dihapus
            for k, tetangga in (('atas', p.getprevious()), ('bawah', p.getnext())):
                if tetangga is not None and tetangga.tag == p.tag and (_wa(_w(tetangga, 'pPr', 'pStyle'), 'val') or awal.get('paragraph')) == sid:
                    ps[k] = 0
        if ps.pop('butir', None):
            for k in ('kiri', 'awal'):
                ps.pop(k, None)
        pertama = p not in sel_p
        for r in p.iter(f'{{{W}}}r'):
            if any(_wa(b, 'type') == 'page' for b in r.findall(f'{{{W}}}br')) and not any(x.text for x in p.iter(f'{{{W}}}t')):
                pisah = True
            ts = [x for x in r.findall(f'{{{W}}}t') if x.text]
            if not ts or next(r.iterancestors(f'{{{W}}}p')) is not p:
                continue
            rp = _w(r, 'rPr')
            h = {**dasar, **rantai(_wa(_w(rp, 'rStyle'), 'val'), rpr, ('rPr',), 'r'), **rpr(rp)}
            if not judul:
                h.pop('tebal', None), h.pop('miring', None)
            else:
                h['tebal'], h['miring'] = bool(h.get('tebal')), bool(h.get('miring'))
            m = g.tanda(HURUF, h)
            g.banyak[_nomor(TANDA.match(m))] += sum(len(x.text) for x in ts)
            ts[0].text = m + ts[0].text
            ts[-1].text += TUTUP
            for x in ts:
                x.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
            if ps is not None:
                if pisah and next(p.iterancestors(f'{{{W}}}tbl'), None) is None:
                    ps['halaman'], pisah = True, False
                ts[0].text = g.tanda(PARAGRAF, ps) + ts[0].text
                ps = None
                if not pertama:
                    ts[0].text = g.tanda(SEL, sel_p[p]) + ts[0].text
                    pertama = True
        if not pertama:                 # sel kosong tetap punya isian dan garis
            r = etree.SubElement(p, f'{{{W}}}r')
            etree.SubElement(r, f'{{{W}}}t').text = g.tanda(SEL, sel_p[p])
        s = _w(pp, 'sectPr')
        if s is not None and (n := semua_bagian.index(s) + 1) < len(semua_bagian):
            pisah = pisah or _wa(_w(semua_bagian[n], 'type'), 'val') != 'continuous'
    bagian = list(akar.iter(f'{{{W}}}sectPr'))
    if bagian:
        ukur = Counter()
        for s in bagian:
            a, b = _w(s, 'pgSz'), _w(s, 'pgMar')
            if a is not None and b is not None:
                ukur[tuple(round(_angka(_wa(x, n), 0) / 20, 1) for x, n in ((a, 'w'), (a, 'h'), (b, 'top'), (b, 'right'), (b, 'bottom'), (b, 'left')))] += 1
        if ukur:
            g.halaman = dict(zip(('lebar', 'tinggi', *SISI), map(abs, ukur.most_common(1)[0][0])))
        try:
            g.tepi = _tepi_docx(asal, utama, bagian)
        except (KeyError, etree.XMLSyntaxError):
            pass
    _salin_zip(asal, tujuan, {utama: etree.tostring(akar, xml_declaration=True, encoding='UTF-8', standalone=True)})


def _kolom_ke_tabel(akar):
    """Bagian berkolom yang pendek dan pindah kolomnya ditulis sendiri menjadi tabel tanpa garis,
    supaya isi yang berdampingan tetap berdampingan di format yang tidak mengenal kolom."""
    badan = _w(akar, 'body')
    q = lambda n: f'{{{W}}}{n}'
    bagian, kumpul = [], []            # [(sectPr, isi)]
    for e in list(badan) if badan is not None else ():
        kumpul.append(e)
        s = e if e.tag == q('sectPr') else _w(e, 'pPr', 'sectPr')
        if s is not None:
            bagian.append((s, [x for x in kumpul if x is not s]))
            kumpul = []
    grup = []                           # bagian yang dimulai di kolom berikutnya digabung dengan sebelumnya
    for s, isi in bagian:
        if grup and _wa(_w(s, 'type'), 'val') == 'nextColumn':
            grup[-1].append((s, isi))
        else:
            grup.append([(s, isi)])
    for gr in grup:
        s, isi = gr[0][0], [x for _, i in gr for x in i]
        n = int(_angka(_wa(_w(s, 'cols'), 'num'), 1))
        ganti = [b for x in isi for b in x.iter(q('br')) if _wa(b, 'type') == 'column']
        if n < 2 or len(ganti) + len(gr) != n or len(isi) > 40 or sum(len(y.text or '') for x in isi for y in x.iter(q('t'))) > 1500:
            continue
        lebar = [_angka(_wa(c, 'w')) for c in _w(s, 'cols').findall(q('col'))]
        if len(lebar) != n or None in lebar:
            uk, mg = _w(s, 'pgSz'), _w(s, 'pgMar')
            lebar = [(_angka(_wa(uk, 'w'), 11906) - _angka(_wa(mg, 'left'), 1440) - _angka(_wa(mg, 'right'), 1440)) / n] * n
        kolom, ke = [[] for _ in range(n)], 0
        tutup = [x for x in isi if _w(x, 'pPr', 'sectPr') is not None]
        for i, (_, bag) in enumerate(gr):
            ke += bool(i)
            for x in bag:
                b = [y for y in x.iter(q('br')) if _wa(y, 'type') == 'column']
                ke = min(ke + len(b), n - 1)
                for y in b:
                    y.getparent().remove(y)
                if x not in tutup or any(y.text for y in x.iter(q('t'))):
                    kolom[ke].append(x)
        if not all(kolom):
            continue
        tb = etree.Element(q('tbl'))
        etree.SubElement(tb, q('tblPr'))
        kisi, tr = etree.SubElement(tb, q('tblGrid')), etree.SubElement(tb, q('tr'))
        isi[0].addprevious(tb)
        for l, k in zip(lebar, kolom):
            etree.SubElement(kisi, q('gridCol')).set(q('w'), str(round(l)))
            tc = etree.SubElement(tr, q('tc'))
            for x in k:
                if x in tutup:
                    e, x = x, copy.deepcopy(x)
                    x.find(q('pPr')).remove(x.find(q('pPr')).find(q('sectPr')))
                    for r in e.findall(q('r')):
                        e.remove(r)
                tc.append(x)
                for i in x.iter(q('ind')):      # kolomnya sudah membatasi lebar
                    for k in ('right', 'end'):
                        i.attrib.pop(q(k), None)
        for s, _ in gr[1:]:
            if (j := _w(s, 'type')) is not None:
                j.set(q('val'), 'continuous')


HAL = '\x00'        # tempat nomor halaman di teks header dan footer


def _tepi_docx(asal, utama, bagian):
    """Header dan footer yang paling sering dipakai: {'bawah': {'teks': [kiri, tengah, kanan], 'huruf': ..., 'awal': bool}}"""
    R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
    hasil, urut_ulang = {}, any(_wa(_w(s, 'pgNumType'), 'start') not in (None, '0', '1') for s in bagian)
    with zipfile.ZipFile(asal) as z:
        d, n = posixpath.split(utama)
        tujuan = {r.get('Id'): posixpath.normpath(posixpath.join(d, r.get('Target'))) for r in etree.fromstring(z.read(f'{d}/_rels/{n}.rels'), XML_AMAN)
                  if r.get('TargetMode') != 'External'}

        def baca(rid):
            for p in etree.fromstring(z.read(tujuan[rid]), XML_AMAN).iter(f'{{{W}}}p'):
                teks, gaya, dalam, kode = '', {}, 0, ''
                for x in p.iter():
                    k = _nama_w(x)
                    if k == 'fldChar':
                        j = _wa(x, 'fldCharType')
                        if j == 'begin':
                            dalam, kode = 1, ''
                        elif j == 'separate':
                            dalam = 2
                        elif j == 'end':
                            teks, dalam = teks + (HAL if re.match(r'\s*PAGE\b', kode) else ''), 0
                    elif k == 'instrText':
                        kode += x.text or ''
                    elif k == 'fldSimple' and re.match(r'\s*PAGE\b', _wa(x, 'instr') or ''):
                        teks += HAL
                    elif k == 't' and dalam != 2 and next((a for a in x.iterancestors(f'{{{W}}}fldSimple')), None) is None:
                        teks += x.text or ''
                    elif k == 'tab' and _nama_w(x.getparent()) == 'r':
                        teks += '\t'
                    elif k == 'rPr' and not gaya and _nama_w(x.getparent()) == 'r':
                        f, b = _w(x, 'rFonts'), _angka(_wa(_w(x, 'sz'), 'val'))
                        gaya = {'huruf': _wa(f, 'ascii'), 'besar': b and b / 2, 'warna': _warna_w(_w(x, 'color'))}
                if teks.strip():
                    b = [s.strip(' ') for s in re.sub('\t+', '\t', teks).split('\t')]
                    letak = [_angka(_wa(x, 'pos'), 0) for x in p.iterfind(f'{{{W}}}pPr/{{{W}}}tabs/{{{W}}}tab')]
                    if not b[0] and len(b) > 1 and letak and min(letak) < 2400:
                        b = b[1:]               # tab pertama hanya menggeser sedikit dari tepi kiri
                    rata = _wa(_w(p, 'pPr', 'jc'), 'val')
                    if len(b) == 1:
                        b = ['', b[0], ''] if rata == 'center' else ['', '', b[0]] if rata in ('right', 'end') else [b[0], '', '']
                    elif len(b) == 2:
                        b = [b[0], '', b[1]]
                    if urut_ulang:
                        b = [s.replace(HAL, '') for s in b]
                    return {'teks': [*b[:2], ' '.join(b[2:])], **{k: v for k, v in gaya.items() if v}}
            return None

        for sisi, jenis in (('atas', 'headerReference'), ('bawah', 'footerReference')):
            lalu, semua, simpan = None, [], {}
            for s in bagian:
                for r in s.findall(f'{{{W}}}{jenis}'):
                    if _wa(r, 'type') in (None, 'default'):
                        lalu = r.get(R + 'id')
                        if lalu not in simpan:
                            simpan[lalu] = baca(lalu)
                semua.append(simpan.get(lalu))
            ada = Counter(json.dumps(x, sort_keys=True) for x in semua if x)
            if ada and sum(ada.values()) * 2 >= len(semua):
                hasil[sisi] = {**json.loads(ada.most_common(1)[0][0]), 'awal': bool(semua[0]) and _nyala(_w(bagian[0], 'titlePg')) is not True}
    return {k: v for k, v in hasil.items() if ''.join(v['teks']).strip()}


def _ukuran(v, em=12.0, akar=12.0):
    """Ukuran CSS atau ODF menjadi poin."""
    m = re.fullmatch(r'\s*(-?[\d.]+)\s*(pt|px|cm|mm|in|em|rem|pc|%)?\s*', v or '')
    if not m or not (n := _angka(m[1])) and n != 0:
        return None
    if not m[2]:
        return 0.0 if n == 0 else None
    return n * {'pt': 1, 'px': 0.75, 'cm': 28.3465, 'mm': 2.83465, 'in': 72, 'em': em, 'rem': akar, 'pc': 12, '%': em / 100}[m[2]]


def _warna_css(v):
    v = (v or '').strip().lower()
    if v in WARNA:
        return WARNA[v]
    if m := re.fullmatch('#([0-9a-f]{6})(?:[0-9a-f]{2})?', v):
        return m[1].upper()
    if m := re.fullmatch('#([0-9a-f])([0-9a-f])([0-9a-f])', v):
        return ''.join(x * 2 for x in m.groups()).upper()
    if (m := re.fullmatch(r'rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+%?))?\s*\)', v)) and m[4] not in ('0', '0%', '0.0'):
        return '%02X%02X%02X' % tuple(min(255, int(x)) for x in m.groups()[:3])
    return None


def _garis_css(v):
    v = (v or '').strip().lower()
    if not v:
        return None
    if re.search(r'\b(none|hidden)\b', v) or v == '0':
        return [0, '']
    lebar = next((x for k in v.split() if (x := _ukuran(k)) is not None), 0.75)
    warna = _warna_css(re.search(r'rgba?\([^)]*\)|#[0-9a-f]+', v)[0]) if re.search(r'rgba?\([^)]*\)|#[0-9a-f]+', v) else next((WARNA[k] for k in v.split() if k in WARNA), None)
    return [round(lebar, 2), warna or '000000']


def _odt(asal, tujuan, g):
    with zipfile.ZipFile(asal) as z:
        isi = etree.fromstring(z.read('content.xml'), XML_AMAN)
        lain = etree.fromstring(z.read('styles.xml'), XML_AMAN) if 'styles.xml' in z.namelist() else None
    N = {k: v for x in (lain, isi) if x is not None for k, v in x.nsmap.items()}
    q = lambda n: '{%s}%s' % (N.get(n.split(':')[0], '-'), n.split(':')[1])
    huruf, semua, bawaan = {}, {}, {}
    for x in (lain, isi):
        if x is None:
            continue
        for f in x.iter(q('style:font-face')):
            huruf[f.get(q('style:name'))] = (f.get(q('svg:font-family')) or '').strip('\'"')
        for s in x.iter(q('style:default-style')):
            bawaan[s.get(q('style:family'))] = s
        for s in x.iter(q('style:style')):
            semua[s.get(q('style:family')), s.get(q('style:name'))] = s

    def teks(s, h):
        for e in s.findall(q('style:text-properties')):
            a = lambda n: e.get(q(n))
            f = huruf.get(a('style:font-name')) or a('fo:font-family')
            b = a('fo:font-size')
            h.update({k: v for k, v in {
                'huruf': f.strip('\'"') if f else None, 'besar': _ukuran(b, h.get('besar', 12)), 'warna': _warna_css(a('fo:color')),
                'tebal': None if a('fo:font-weight') is None else a('fo:font-weight') in ('bold', '700', '800', '900')}.items() if v is not None})
            if a('fo:background-color'):
                h['sorot'] = _warna_css(a('fo:background-color'))

    def paragraf(s, h):
        for e in s.findall(q('style:paragraph-properties')):
            a = lambda n: e.get(q(n))
            r = a('fo:text-align')
            t = a('fo:line-height')
            for k, v in {'rata': {'start': 'left', 'end': 'right'}.get(r, r), 'kiri': _ukuran(a('fo:margin-left') or a('fo:margin')),
                         'kanan': _ukuran(a('fo:margin-right') or a('fo:margin')), 'atas': _ukuran(a('fo:margin-top') or a('fo:margin')),
                         'bawah': _ukuran(a('fo:margin-bottom') or a('fo:margin')), 'awal': _ukuran(a('fo:text-indent')),
                         'baris': _angka(t[:-1]) / 100 if t and t.endswith('%') and _angka(t[:-1]) else None,
                         'pas': _ukuran(t) if t and not t.endswith('%') else None,
                         'halaman': True if a('fo:break-before') == 'page' else None}.items():
                if v is not None:
                    h[k] = v
            if a('fo:background-color'):
                h['latar'] = _warna_css(a('fo:background-color'))

    def rantai(jenis, nama, *baca):
        urut, lihat = [], set()
        while (jenis, nama) in semua and nama not in lihat:
            lihat.add(nama)
            urut.append(semua[jenis, nama])
            nama = urut[-1].get(q('style:parent-style-name'))
        return urut[::-1]

    def beri(e, atribut, h, p):
        """Tandai teks di e.text atau e.tail."""
        t = getattr(e, atribut)
        if not t or not t.strip() and '\n' in t:
            return
        m = g.tanda(HURUF, {k: v for k, v in h.items() if p['judul'] or k != 'tebal'})
        g.banyak[_nomor(TANDA.match(m))] += len(t)
        setattr(e, atribut, p.pop('tanda', '') + m + t + TUTUP)

    def jalan(e, h, p):
        beri(e, 'text', h, p)
        for c in e:
            if not isinstance(c.tag, str):
                continue
            if c.tag in (q('text:span'), q('text:a')):
                k = dict(h)
                for s in rantai('text', c.get(q('text:style-name'))):
                    teks(s, k)
                jalan(c, k, p)
            beri(c, 'tail', h, p)

    badan = next(isi.iter(q('office:text')), None)
    if badan is None:
        raise ValueError('bukan dokumen teks')
    sel, lebar_odt = {}, {}
    for t in badan.iter(q('table:table')):
        kisi = []
        for k in t.iter(q('table:table-column')):
            l = next((_ukuran(e.get(q('style:column-width'))) for s in rantai('table-column', k.get(q('table:style-name')))
                      for e in s.findall(q('style:table-column-properties'))), None)
            if l is None and (r := next((e.get(q('style:rel-column-width')) for s in rantai('table-column', k.get(q('table:style-name')))
                                         for e in s.findall(q('style:table-column-properties'))), None)):
                l = -(_angka(r.rstrip('*'), 0))     # bagian dari 65535, dihitung setelah ukuran halaman diketahui
            kisi += [l] * int(k.get(q('table:number-columns-repeated')) or 1)
        for b in t.iter(q('table:table-row')):
            letak = 0
            for c in b:
                n = int(c.get(q('table:number-columns-spanned')) or 1)
                if n == 1 and letak < len(kisi) and c.tag == q('table:table-cell'):
                    lebar_odt[c] = kisi[letak]
                letak += 1
    for c in badan.iter(q('table:table-cell')):
        h = {}
        for s in rantai('table-cell', c.get(q('table:style-name'))):
            for e in s.findall(q('style:table-cell-properties')):
                a = lambda n: e.get(q(n))
                gs = h.setdefault('garis', {k: [0, ''] for k in SISI})
                for k, n in zip(SISI, ('top', 'right', 'bottom', 'left')):
                    if (b := _garis_css(a(f'fo:border-{n}') or a('fo:border'))) is not None:
                        gs[k] = b
                h['latar'] = _warna_css(a('fo:background-color')) or h.get('latar')
                h['tegak'] = {'middle': 'center'}.get(a('style:vertical-align'), a('style:vertical-align')) or None
        h['lebar'] = lebar_odt.get(c)
        if h and (p := next((x for x in c if x.tag in (q('text:p'), q('text:h'))), None)) is not None:
            sel[p] = h
    for p in badan.iter(q('text:p'), q('text:h')):
        h, pp = {}, {}
        for s in ([bawaan['paragraph']] if 'paragraph' in bawaan else []) + rantai('paragraph', p.get(q('text:style-name'))):
            teks(s, h)
            paragraf(s, pp)
        judul = p.tag == q('text:h')
        h['tebal'] = bool(h.get('tebal'))
        if any(x.tag == q('text:list-item') for x in p.iterancestors()):
            pp.pop('kiri', None), pp.pop('awal', None)
        k = {'judul': judul, 'tanda': (g.tanda(SEL, sel[p]) if p in sel else '') + g.tanda(PARAGRAF, pp)}
        jalan(p, h, k)
        if p in sel and 'tanda' in k:
            p.text = g.tanda(SEL, sel[p]) + (p.text or '')
    if lain is not None and (e := next(lain.iter(q('style:page-layout-properties')), None)) is not None:
        a = lambda n: _ukuran(e.get(q(n)))
        u = [a('fo:page-width'), a('fo:page-height')] + [a(f'fo:margin-{n}') if a(f'fo:margin-{n}') is not None else a('fo:margin') for n in ('top', 'right', 'bottom', 'left')]
        if None not in u:
            g.halaman = dict(zip(('lebar', 'tinggi', *SISI), u))
    ruang = g.halaman['lebar'] - g.halaman['kiri'] - g.halaman['kanan'] if g.halaman else 482
    for h in g.daftar:
        if (h.get('lebar') or 0) < 0:
            h['lebar'] = -h['lebar'] / 65535 * ruang
    _salin_zip(asal, tujuan, {'content.xml': etree.tostring(isi, xml_declaration=True, encoding='UTF-8')})


# ---- HTML dan EPUB

BLOK = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'td', 'th', 'div', 'dt', 'dd', 'blockquote', 'section', 'article', 'main',
        'header', 'footer', 'aside', 'body', 'caption', 'figcaption', 'address', 'center', 'figure', 'nav'}
LEWATI = {'script', 'style', 'pre', 'code', 'math', 'svg', 'head', 'title', 'textarea', 'select', 'button', 'template', 'noscript', 'kbd', 'samp'}
TURUN = ('font-family', 'font-size', 'color', 'text-align', 'line-height', 'text-indent', 'font-weight')
UMUM = {'serif': 'Times New Roman', 'sans-serif': 'Arial', 'monospace': 'Courier New', 'system-ui': 'Segoe UI', '-apple-system': None,
        'ui-sans-serif': None, 'ui-serif': None, 'blinkmacsystemfont': None, 'inherit': None, 'initial': None}


def _aturan_css(css):
    """Aturan sederhana dari CSS: [(bobot, urutan, pencocok, {sifat: nilai})]. @media dan sejenisnya dilewati."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    hasil, halaman, i = [], {}, 0
    while (a := css.find('{', i)) >= 0:
        dalam, b = 1, a + 1
        while b < len(css) and dalam:
            dalam += {'{': 1, '}': -1}.get(css[b], 0)
            b += 1
        pilih, isi, i = css[i:a].split(';')[-1].strip(), css[a + 1:b - 1], b
        if pilih.startswith('@'):
            if pilih == '@page':
                halaman.update(_sifat(isi))
            continue
        s = _sifat(isi)
        for p in pilih.split(',') if s else ():
            k = _pilihan(p.strip())
            if k:
                hasil.append((k[0], len(hasil), k[1], s))
    return hasil, halaman


def _sifat(teks):
    h = {}
    for d in re.split(r';(?![^(]*\))', teks or ''):
        k, ada, v = d.partition(':')
        if ada:
            h[k.strip().lower()] = re.sub(r'\s*!important\s*$', '', v.strip())
    return h


def _pilihan(p):
    """Selektor seperti `table.x tr > td.y`. Yang memakai pseudo atau atribut dilewati."""
    if not p or re.search(r'[:\[+~]', p):
        return None
    langkah = [('>' if k == '>' else ' ', x) for k, x in re.findall(r'(>|)\s*([^\s>]+)', p)]
    urai = []
    for sambung, x in langkah:
        m = re.fullmatch(r'(\*|[\w-]+)?((?:[.#][\w-]+)*)', x)
        if not m:
            return None
        nama = (m[1] or '*').lower()
        kls = re.findall(r'([.#])([\w-]+)', m[2])
        urai.append((sambung, nama, {v for t, v in kls if t == '.'}, {v for t, v in kls if t == '#'}))
    bobot = (sum(len(u[3]) for u in urai), sum(len(u[2]) for u in urai), sum(u[1] != '*' for u in urai))

    def pas(e, u):
        return isinstance(e.tag, str) and u[1] in ('*', _nama(e)) and u[2] <= set((e.get('class') or '').split()) and all(e.get('id') == i for i in u[3])

    def cocok(e, n=len(urai) - 1):
        if not pas(e, urai[n]):
            return False
        if n == 0:
            return True
        atas = e.getparent()
        while atas is not None:
            if cocok(atas, n - 1):
                return True
            if urai[n][0] == '>':
                return False
            atas = atas.getparent()
        return False
    return bobot, cocok


def _nama(e):
    return e.tag.rpartition('}')[2].lower() if isinstance(e.tag, str) else ''


def _kotak(v):
    x = re.findall(r'[^\s(]+(?:\([^)]*\))?', v or '')
    return dict(zip(SISI, {1: x * 4, 2: x * 2, 3: [*x, x[1]] if len(x) == 3 else x, 4: x}.get(len(x), [None] * 4)))


def _tandai_pohon(akar, css, g):
    aturan, halaman = _aturan_css(css)
    aturan.sort(key=lambda a: a[:2])
    if halaman.get('size'):
        u = [_ukuran(x) for x in halaman.get('size', '').split()]
        l, t = (u if len(u) == 2 and None not in u else (612, 792) if 'letter' in halaman.get('size', '') else (595.3, 841.9))
        m = {k: _ukuran(v) for k, v in _kotak(halaman.get('margin', '20mm')).items()}
        if None not in m.values():
            g.halaman = {'lebar': l, 'tinggi': t, **m}

    def gaya_huruf(s, besar):
        f = next((UMUM.get(x.lower(), x) for k in s.get('font-family', '').split(',') if (x := k.strip(' \'"')) and UMUM.get(x.lower(), x)), None)
        return {'huruf': f, 'besar': round(besar, 1) if 'font-size' in s else None, 'warna': _warna_css(s.get('color'))}

    def jalan(e, turun, besar, blok, sorot, luar=None):
        nama = _nama(e)
        if not nama or nama in LEWATI:
            return
        s = {}
        for a, k in (('align', 'text-align'), ('bgcolor', 'background-color'), ('valign', 'vertical-align')):
            if e.get(a):
                s[k] = e.get(a)
        if nama == 'center':
            s['text-align'] = 'center'
        if nama == 'font':
            s.update({k: e.get(a) for a, k in (('color', 'color'), ('face', 'font-family')) if e.get(a)})
        for *_, cocok, isi in aturan:
            if cocok(e):
                s.update(isi)
        s.update(_sifat(e.get('style')))
        if 'background' in s and 'background-color' not in s:
            s['background-color'] = next((x for x in re.findall(r'rgba?\([^)]*\)|[^\s]+', s['background']) if _warna_css(x)), '')
        if s.get('display') == 'none':
            e.text = None
            for c in list(e):
                e.remove(c)
            return
        if 'font' in s and (m := re.search(r'([\d.]+(?:pt|px|em|rem|%))(?:/(\S+))?\s+(.+)$', s['font'])):
            s.setdefault('font-size', m[1]), s.setdefault('font-family', m[3])
            if m[2]:
                s.setdefault('line-height', m[2])
        if s.get('font-size') and (b := _ukuran(s['font-size'], besar)):
            besar = b
        elif 'font-size' in s:
            s.pop('font-size')
        elif nama in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6') and 'font-size' in turun:
            besar *= {'h1': 2, 'h2': 1.5, 'h3': 1.17, 'h4': 1, 'h5': 0.83, 'h6': 0.67}[nama]
        turun = {**turun, **{k: s[k] for k in TURUN if k in s and s[k] not in ('inherit', 'initial', 'unset')}}
        latar = _warna_css(s.get('background-color'))
        if nama in BLOK:
            blok = {'judul': nama[0] == 'h' and nama[1:].isdigit(), 'awal': True, 'sel': None, 'turunan': blok}
            m = _kotak(s.get('margin'))
            for k, n in zip(SISI, ('top', 'right', 'bottom', 'left')):
                m[k] = _ukuran(s.get(f'margin-{n}') or m.get(k), besar)
            t = turun.get('line-height', '')
            sel = nama in ('td', 'th')
            luar = {} if sel or not luar else dict(luar)
            polos = nama in ('body', 'main', 'section', 'article', 'header', 'footer', 'nav')
            pas = _ukuran(t, besar)
            blok['p'] = {'rata': turun.get('text-align') if turun.get('text-align') in ('left', 'right', 'center', 'justify') else None,
                         'baris': _angka(t) and _angka(t) / 1.17 or (pas / besar / 1.17 if pas else None), 'awal': _ukuran(turun.get('text-indent'), besar)}
            if not sel and not polos and nama != 'li':
                blok['p'].update({'atas': m['atas'], 'bawah': m['bawah'], 'kiri': m['kiri'], 'kanan': m['kanan'], 'latar': latar,
                                  'halaman': True if 'always' in (s.get('page-break-before', ''), s.get('break-before', '')) or s.get('break-before') == 'page' else None})
                for k in ('kiri', 'kanan'):
                    if luar.get(k):
                        blok['p'][k] = (blok['p'][k] or 0) + luar[k]
                for k in ('atas', 'latar', 'halaman'):
                    blok['p'][k] = blok['p'][k] if blok['p'][k] is not None else luar.get(k)
                if nama in ('div', 'blockquote'):
                    luar = {k: blok['p'][k] for k in ('kiri', 'kanan', 'atas', 'bawah', 'latar', 'halaman')}
                elif luar.get('bawah') and not blok['p']['bawah'] and e.getnext() is None:
                    blok['p']['bawah'] = luar['bawah']
            if sel:
                h = {'latar': latar, 'tegak': {'middle': 'center'}.get(s.get('vertical-align'), s.get('vertical-align') if s.get('vertical-align') in ('top', 'bottom') else None)}
                gs = {k: _garis_css(s.get(f'border-{n}') or s.get('border')) for k, n in zip(SISI, ('top', 'right', 'bottom', 'left'))}
                if any(gs.values()):
                    h['garis'] = {k: v or [0, ''] for k, v in gs.items()}
                baris = e.getparent()
                if latar is None and baris is not None:
                    for x in (baris, baris.getparent()):
                        if x is not None and _nama(x) in ('tr', 'thead', 'tbody') and h['latar'] is None:
                            h['latar'] = _warna_css(x.get('bgcolor') or {**{k: v for *_, c, i in aturan if c(x) for k, v in i.items()}, **_sifat(x.get('style'))}.get('background-color') or
                                                    {**{k: v for *_, c, i in aturan if c(x) for k, v in i.items()}, **_sifat(x.get('style'))}.get('background'))
                if any(v is not None for v in h.values()):
                    blok['sel'] = g.tanda(SEL, h)
            sorot = None
        elif latar and latar != 'FFFFFF':
            sorot = latar

        def beri(x, atribut):
            t = getattr(x, atribut)
            if not t or not t.strip():
                return
            h = gaya_huruf(turun, besar)
            h['sorot'] = sorot
            if blok and blok['judul'] and 'font-weight' in turun:
                h['tebal'] = turun['font-weight'] in ('bold', 'bolder', '600', '700', '800', '900')
            if any(v is not None for v in h.values()):
                m = g.tanda(HURUF, h)
                g.banyak[_nomor(TANDA.match(m))] += len(t.strip())
                kiri, kanan = t[:len(t) - len(t.lstrip())], t[len(t.rstrip()):]
                t = kiri + m + t.strip() + TUTUP + kanan
            if blok and blok['awal']:
                blok['awal'] = False
                if any(v is not None for v in blok['p'].values()):
                    t = g.tanda(PARAGRAF, blok['p']) + t.lstrip()
                if blok['sel']:
                    t, blok['sel'] = blok['sel'] + t.lstrip(), None
            setattr(x, atribut, t)

        beri(e, 'text')
        for c in e:
            jalan(c, turun, besar, blok, sorot, luar)
            if luar and _nama(c) in BLOK:       # jarak atas dan ganti halaman hanya untuk paragraf pertama
                luar['atas'] = luar['halaman'] = None
            if blok and _nama(c) in BLOK:
                blok['awal'] = True         # teks setelah blok dalam menjadi paragraf baru
            beri(c, 'tail')
        if blok and nama in ('td', 'th') and blok['sel']:
            e.text = blok['sel'] + (e.text or '')

    badan = next((e for e in akar.iter() if _nama(e) == 'body'), akar)
    s = {}
    for *_, cocok, isi in aturan:
        if badan.getparent() is not None and cocok(badan.getparent()):
            s.update(isi)
    besar = _ukuran(s.get('font-size'), 12) or 12.0
    jalan(badan, {k: s[k] for k in TURUN if k in s}, besar, None, None)


def tandai_html(teks):
    """Tandai HTML. Hasil: (teks baru, Gaya atau None)."""
    from lxml import html as lh
    g = Gaya()
    akar = lh.document_fromstring(teks.encode('utf-8'), parser=lh.HTMLParser(encoding='utf-8', no_network=True))
    _tandai_pohon(akar, '\n'.join(s.text or '' for s in akar.iter('style')), g)
    return (etree.tostring(akar, method='html', encoding='unicode'), g) if g else (teks, None)


def _epub(asal, tujuan, g):
    ganti = {}
    with zipfile.ZipFile(asal) as z:
        ada = set(z.namelist())
        for n in ada:
            if not n.lower().endswith(('.xhtml', '.html', '.htm')):
                continue
            try:
                akar = etree.fromstring(z.read(n), XML_AMAN)
            except etree.XMLSyntaxError:
                continue
            css = []
            for e in akar.iter():
                if _nama(e) == 'style':
                    css.append(e.text or '')
                elif _nama(e) == 'link' and 'stylesheet' in (e.get('rel') or ''):
                    p = posixpath.normpath(posixpath.join(posixpath.dirname(n), e.get('href') or ''))
                    if p in ada:
                        css.append(z.read(p).decode('utf-8', 'replace'))
            _tandai_pohon(akar, '\n'.join(css), g)
            ganti[n] = etree.tostring(akar, xml_declaration=True, encoding='UTF-8')
    _salin_zip(asal, tujuan, ganti)


# ---- RTF

def _rtf(asal, tujuan, g):
    data = asal.read_bytes().decode('latin-1')
    huruf, warna = {}, [None]
    if m := re.search(r'\{\\fonttbl(.*?\}\s*)\}', data, re.S):
        for f in re.finditer(r'\{\\f(\d+)((?:[^{}]|\{[^{}]*\})*)\}', m[1]):
            nama = re.sub(r'\{[^{}]*\}|\\[a-z]+-?\d* ?', '', f[2])
            huruf[int(f[1])] = nama.split(';')[0].strip()
    if m := re.search(r'\{\\colortbl\s*(.*?)\}', data, re.S):
        warna = [('%02X%02X%02X' % tuple(int(x) for x in c.groups())) if (c := re.search(r'\\red(\d+)\\green(\d+)\\blue(\d+)', k)) else None
                 for k in m[1].split(';')]
    cari = lambda n: warna[n] if n is not None and 0 <= n < len(warna) else None
    lewat = {'fonttbl', 'colortbl', 'stylesheet', 'info', 'pict', 'header', 'footer', 'headerl', 'headerr', 'headerf', 'footerl', 'footerr',
             'footerf', 'footnote', 'listtable', 'listoverridetable', 'fldinst', 'object', 'themedata', 'datastore', 'latentstyles', 'generator',
             'rsidtbl', 'xmlnstbl', 'pntext', 'listtext', 'bkmkstart', 'bkmkend', 'shppict', 'nonshppict', 'mmathPr', 'pgdsctbl'}
    u = lambda t: '{\\uc0' + ''.join(f'\\u{ord(c) - 65536} ' for c in t) + '}'
    awal_r = {'huruf': huruf.get(0), 'besar': 12.0, 'warna': '000000'}
    # keadaan ikut kurung kurawal; sel dan paragraf dicatat bersama posisinya
    r, p, diam, tumpuk, keluar, baru, terbuka = dict(awal_r), {}, False, [], [], True, None
    isi_sel = dalam_tabel = False
    ukur, sel, kini, letak, batas_sel, sisi = {}, [], None, 0, 0, None

    def tutup():
        nonlocal terbuka
        if terbuka:
            keluar.append(u(TUTUP))
            terbuka = None

    for m in re.finditer(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|([\r\n]+)|([^\\{}\r\n]+)", data, re.S):
        k, n, heks, simbol, kurung, _, teks = m.groups()
        n = int(n) if n else None
        if kurung == '{':
            tutup()
            tumpuk.append((dict(r), dict(p), diam))
        elif kurung == '}':
            tutup()
            if tumpuk:
                r, p, diam = tumpuk.pop()
        elif simbol == '*' or k in lewat:
            diam = True
        elif k and not diam:
            if k == 'plain':
                r = dict(awal_r)
            elif k == 'pard':
                p, dalam_tabel = {}, False
            elif k == 'f':
                r['huruf'] = huruf.get(n, r.get('huruf'))
            elif k == 'deff':
                awal_r['huruf'] = r['huruf'] = huruf.get(n)
            elif k == 'outlinelevel':
                p['judul'] = True
            elif k == 'b':
                r['tebal'] = n != 0
            elif k == 'fs' and n:
                r['besar'] = n / 2
            elif k == 'cf':
                r['warna'] = cari(n) or '000000'
            elif k in ('highlight', 'cb', 'chcbpat'):
                r['sorot'] = cari(n) if n else None
            elif k in ('ql', 'qr', 'qc', 'qj'):
                p['rata'] = {'ql': 'left', 'qr': 'right', 'qc': 'center', 'qj': 'justify'}[k]
            elif k in ('li', 'ri', 'fi', 'sb', 'sa') and n is not None:
                p[{'li': 'kiri', 'ri': 'kanan', 'fi': 'awal', 'sb': 'atas', 'sa': 'bawah'}[k]] = n / 20
            elif k == 'sl' and n:
                p['pas' if n < 0 else 'baris'] = abs(n) / (20 if n < 0 else 240)
            elif k == 'intbl':
                dalam_tabel = True
            elif k in ('ls', 'ilvl'):
                p['butir'] = True
            elif k in ('page', 'pagebb', 'sbkpage'):
                p['halaman'] = True
            elif k in ('paperw', 'paperh', 'margl', 'margr', 'margt', 'margb') and n:
                ukur[k] = n / 20
            elif k in ('par', 'cell', 'row', 'sect', 'nestcell'):
                tutup()
                baru = True
                if k == 'cell':
                    letak, isi_sel = letak + 1, True
                elif k == 'row':
                    letak = 0
            elif k == 'trowd':
                sel, kini, letak, batas_sel, isi_sel = [], {'garis': {x: [0, ''] for x in SISI}}, 0, 0, True
            elif k == 'trleft':
                batas_sel = n or 0
            elif kini is not None and k in ('clbrdrt', 'clbrdrr', 'clbrdrb', 'clbrdrl'):
                sisi = dict(zip('trbl', SISI))[k[-1]]
            elif kini is not None and sisi and k in ('brdrs', 'brdrw', 'brdrcf', 'brdrnone', 'brdrnil', 'brdrdb', 'brdrth', 'brdrdot', 'brdrdash'):
                b = kini['garis'][sisi]
                if k == 'brdrw':
                    b[0] = (n or 0) / 20
                elif k == 'brdrcf':
                    b[1] = cari(n) or '000000'
                else:
                    kini['garis'][sisi] = [0, ''] if k in ('brdrnone', 'brdrnil') else [b[0] or 0.5, b[1] or '000000']
            elif kini is not None and k == 'clcbpat':
                kini['latar'] = cari(n)
            elif kini is not None and k in ('clvertalt', 'clvertalc', 'clvertalb'):
                kini['tegak'] = {'t': 'top', 'c': 'center', 'b': 'bottom'}[k[-1]]
            elif kini is not None and k == 'cellx' and n is not None:
                kini['lebar'], batas_sel = (n - batas_sel) / 20 or None, n
                sel.append(kini)
                kini, sisi = {'garis': {x: [0, ''] for x in SISI}}, None
        elif simbol in ('\r', '\n'):
            tutup()
            baru = True
        if diam or not (teks and teks.strip() or heks or k == 'u' or simbol in ('~', '{', '}', '\\')):
            if terbuka and k and k not in ('line', 'tab', 'uc') and not teks:
                tutup()                 # sifat huruf mungkin berubah
            keluar.append(m[0])
            continue
        if not terbuka:
            rr = r if p.get('judul') else {x: v for x, v in r.items() if x != 'tebal'}
            t = g.tanda(HURUF, rr)
            if baru:
                pp = {x: v for x, v in p.items() if x != 'judul'}
                if pp.pop('butir', None):
                    pp.pop('kiri', None), pp.pop('awal', None)
                t, baru = g.tanda(PARAGRAF, pp) + t, False
                if isi_sel and dalam_tabel and letak < len(sel):
                    t = g.tanda(SEL, sel[letak]) + t
                isi_sel = False
                p.pop('halaman', None)
            terbuka = g.tanda(HURUF, rr)
            keluar.append(u(t))
        g.banyak[_nomor(TANDA.match(terbuka))] += len(teks or 'x')
        keluar.append(m[0])
    if ukur:
        d = {'paperw': 612, 'paperh': 792, 'margt': 72, 'margr': 90, 'margb': 72, 'margl': 90, **ukur}
        g.halaman = dict(zip(('lebar', 'tinggi', *SISI), (d[k] for k in ('paperw', 'paperh', 'margt', 'margr', 'margb', 'margl'))))
    tujuan.write_bytes(''.join(keluar).encode('latin-1'))


# ---------------------------------------------------------------- menerapkan ke format tujuan

def satukan(x):
    """Gabungkan teks yang bersebelahan. Pembaca RTF kadang memecahnya per huruf."""
    if isinstance(x, dict):
        return {k: satukan(v) for k, v in x.items()}
    if not isinstance(x, list):
        return x
    hasil = []
    for v in x:
        if isinstance(v, dict) and v.get('t') == 'Str' and hasil and isinstance(hasil[-1], dict) and hasil[-1].get('t') == 'Str':
            hasil[-1] = {'t': 'Str', 'c': hasil[-1]['c'] + v['c']}
        else:
            hasil.append(satukan(v))
    return hasil


def buka_kutipan(x):
    """Pandoc membaca paragraf menjorok di Word dan ODT sebagai kutipan. Jaraknya sudah dibawa gaya."""
    if isinstance(x, dict):
        return {k: buka_kutipan(v) for k, v in x.items()}
    if not isinstance(x, list):
        return x
    hasil = []
    for v in x:
        if isinstance(v, dict) and v.get('t') == 'BlockQuote':
            hasil += buka_kutipan(v['c'])
        else:
            hasil.append(buka_kutipan(v))
    return hasil


def lebar_kolom(x, g):
    """Isi lebar kolom tabel dari lebar sel di file asal."""
    if isinstance(x, list):
        return [lebar_kolom(v, g) for v in x]
    if not isinstance(x, dict):
        return x
    x = {k: lebar_kolom(v, g) for k, v in x.items()}
    if x.get('t') != 'Table':
        return x
    _, _, kolom, kepala, badan, kaki = x['c']
    ruang = g.halaman['lebar'] - g.halaman['kiri'] - g.halaman['kanan'] if g.halaman else 482
    lebar = [None] * len(kolom)
    for _, sel in kepala[1] + [b for bd in badan for b in bd[2] + bd[3]] + kaki[1]:
        if len(sel) == len(kolom) and all(s[3] == 1 for s in sel):
            for n, s in enumerate(sel):
                for m in TANDA.finditer(json.dumps(s[4][:1], ensure_ascii=False)) if lebar[n] is None else ():
                    if m[1] == SEL:
                        lebar[n] = g.daftar[_nomor(m)].get('lebar')
    if all(lebar) and ruang > 0:
        bagi = max(ruang, sum(lebar))
        x['c'][2] = [[k[0], {'t': 'ColWidth', 'c': round(l / bagi, 4)}] for k, l in zip(kolom, lebar)]
    return x


def bersihkan(x):
    """Buang semua tanda dari susunan dokumen (untuk pratinjau teks)."""
    if isinstance(x, dict):
        return {k: bersihkan(v) for k, v in x.items()}
    if isinstance(x, list):
        h = [bersihkan(v) for v in x]
        return [v for v in h if not (isinstance(v, dict) and v.get('t') == 'Str' and v['c'] == '')]
    return tanpa_tanda(x) if isinstance(x, str) and '\ueea2' in x or isinstance(x, str) and TUTUP in x else x


def _pecah(teks):
    """'<R5>abc</>' -> [('R', 5), 'abc', ('/', None)]"""
    hasil, i = [], 0
    for m in TANDA.finditer(teks):
        if m.start() > i:
            hasil.append(teks[i:m.start()])
        hasil.append((m[1], _nomor(m)) if m[1] else (TUTUP, None))
        i = m.end()
    if i < len(teks):
        hasil.append(teks[i:])
    return hasil


def susun(blok, g, ke):
    """Ganti tanda dengan gaya untuk tujuan html, epub, typst, atau rtf. Untuk docx dan odt lihat terapkan()."""
    alat = {'html': _KeHtml, 'epub': _KeHtml, 'typst': _KeTypst, 'rtf': _KeRtf}[ke](g)

    def sebaris(xs, ambil, judul):
        hasil, tumpuk = [], []
        taruh = lambda v: (tumpuk[-1][1] if tumpuk else hasil).append(v)

        def tutup():
            n, isi = tumpuk.pop()
            for v in alat.huruf(g.daftar[n], isi, judul) if isi else ():
                taruh(v)
        for x in xs:
            if x['t'] == 'Str':
                for b in _pecah(x['c']):
                    if isinstance(b, str):
                        taruh({'t': 'Str', 'c': b})
                    elif b[0] == HURUF:
                        tumpuk.append((b[1], []))
                    elif b[0] == TUTUP:
                        if tumpuk:
                            tutup()
                    else:
                        ambil.setdefault(b[0], b[1])
                continue
            if x['t'] in ('Emph', 'Strong', 'Underline', 'Strikeout', 'Superscript', 'Subscript', 'SmallCaps'):
                x = {'t': x['t'], 'c': sebaris(x['c'], ambil, judul)}
            elif x['t'] in ('Quoted', 'Link', 'Span', 'Cite'):
                c = list(x['c'])
                c[1] = sebaris(c[1], ambil, judul)
                x = {'t': x['t'], 'c': c}
            elif x['t'] == 'Note':
                x = {'t': 'Note', 'c': jalan(x['c'], {})}
            elif x['t'] in ('Code', 'Math'):
                x = bersihkan(x)
            taruh(x)
        while tumpuk:
            tutup()
        return hasil

    def tabel(b, _):
        def telusur(x):
            if isinstance(x, list) and len(x) == 5 and isinstance(x[1], dict) and str(x[1].get('t', '')).startswith('Align') and isinstance(x[4], list):
                ambil = {}
                isi = jalan(x[4], ambil)
                attr = alat.sel(g.daftar[ambil[SEL]], x[0]) if SEL in ambil else x[0]
                if SEL in ambil and ke == 'rtf':
                    isi = alat.isi_sel(ambil[SEL], isi)
                return [attr, *x[1:4], isi]
            return [telusur(v) for v in x] if isinstance(x, list) else x
        c = list(b['c'])
        c[1] = [c[1][0], jalan(c[1][1], {})]
        c[3:] = [telusur(v) for v in c[3:]]
        return {'t': 'Table', 'c': c}

    def jalan(xs, ambil_sel):
        hasil = []
        for b in xs:
            t = b['t']
            if t in ('Para', 'Plain', 'Header'):
                ambil = {}
                isi = sebaris(b['c'][2] if t == 'Header' else b['c'], ambil, t == 'Header')
                if SEL in ambil:
                    ambil_sel.setdefault(SEL, ambil[SEL])
                b = {'t': t, 'c': [*b['c'][:2], isi] if t == 'Header' else isi}
                if not isi:
                    continue
                hasil += alat.paragraf(g.daftar[ambil[PARAGRAF]], b) if PARAGRAF in ambil else [b]
                continue
            if t == 'Table':
                b = tabel(b, None)
            elif t in ('BlockQuote', 'Div', 'Figure'):
                c = b['c'] if t == 'BlockQuote' else b['c'][-1]
                c = jalan(c, ambil_sel)
                b = {'t': t, 'c': c if t == 'BlockQuote' else [*b['c'][:-1], c]}
            elif t in ('BulletList', 'OrderedList'):
                c = b['c'] if t == 'BulletList' else b['c'][1]
                c = [jalan(i, ambil_sel) for i in c]
                b = {'t': t, 'c': c if t == 'BulletList' else [b['c'][0], c]}
            elif t == 'DefinitionList':
                b = {'t': t, 'c': [[sebaris(i, {}, False), [jalan(d, ambil_sel) for d in ds]] for i, ds in b['c']]}
            elif t == 'LineBlock':
                b = {'t': t, 'c': [sebaris(i, {}, False) for i in b['c']]}
            else:
                b = bersihkan(b)
            hasil.append(b)
        return hasil
    return jalan(blok, {})


def _css_huruf(h):
    s = []
    if h.get('huruf'):
        n = re.sub(r'[^\w \-]', '', h['huruf'])
        s.append(f"font-family:'{n}',{_golongan(n)}")
    for k, f in (('besar', 'font-size:{:g}pt'), ('warna', 'color:#{}'), ('sorot', 'background-color:#{}')):
        if h.get(k):
            s.append(f.format(h[k]))
    if 'tebal' in h:
        s.append('font-weight:' + ('bold' if h['tebal'] else 'normal'))
    if 'miring' in h:
        s.append('font-style:' + ('italic' if h['miring'] else 'normal'))
    return ';'.join(s)


def _golongan(n):
    n = n.lower()
    return 'monospace' if re.search('courier|consol|mono|menlo', n) else 'serif' if re.search('times|serif|georgia|cambria|garamond|book|roman|palatino|tinos', n) and 'sans' not in n else 'sans-serif'


class _KeHtml:
    def __init__(self, g):
        self.dasar = g.dasar()

    def huruf(self, h, isi, judul):
        beda = {k: v for k, v in h.items() if judul or self.dasar.get(k) != v}
        s = _css_huruf(beda)
        return [{'t': 'Span', 'c': [['', [], [['style', s]]], isi]}] if s else isi

    def paragraf(self, p, b):
        s = [f'text-align:{p["rata"]}'] if p.get('rata') else []
        for k, n in (('atas', 'top'), ('kanan', 'right'), ('bawah', 'bottom'), ('kiri', 'left')):
            if k in p or k in ('atas', 'bawah') and b['t'] != 'Header':
                s.append(f'margin-{n}:{p.get(k, 0):g}pt')
        if p.get('awal'):
            s.append(f'text-indent:{p["awal"]:g}pt')
        if p.get('baris'):
            s.append(f'line-height:{p["baris"] * 1.17:.3g}')
        elif p.get('pas'):
            s.append(f'line-height:{p["pas"]:g}pt')
        if p.get('latar'):
            s.append(f'background-color:#{p["latar"]}')
        if p.get('halaman'):
            s.append('break-before:page')
        if not s:
            return [b]
        return [{'t': 'Div', 'c': [['', ['gp'], [['style', ';'.join(s)]]], [b]]}]

    def sel(self, h, attr):
        s = ['font-weight:inherit']
        s += [f'background-color:#{h["latar"]}' if h.get('latar') else 'background-color:transparent']
        for k, n in zip(SISI, ('top', 'right', 'bottom', 'left')):
            if 'garis' in h:
                l, w = h['garis'][k]
                s.append(f'border-{n}:' + (f'{max(l, 0.5):g}pt solid #{w}' if l else 'none'))
        if h.get('isi'):
            s.append('padding:' + ' '.join(f'{v:g}pt' for v in h['isi']))
        if h.get('tegak'):
            s.append('vertical-align:' + {'center': 'middle'}.get(h['tegak'], h['tegak']))
        return [attr[0], attr[1], [x for x in attr[2] if x[0] != 'style'] + [['style', ';'.join(s)]]]


def css_dokumen(g):
    """CSS tambahan: huruf dasar dan ukuran halaman."""
    s = ['.gp > :is(p,h1,h2,h3,h4,h5,h6) { margin: 0; } .gp { white-space: pre-wrap; } td > .gp, th > .gp, li > .gp { margin: 0; }',
         'td, th { font-size: inherit; padding: 1pt 5.4pt; } table { font-size: 1em; margin: 0; }']
    d = _css_huruf(g.dasar())
    s.append(f'body {{ {d}; line-height: 1.17; }}' if d else '')
    if h := g.halaman:
        lebar = h['lebar'] - h['kiri'] - h['kanan']
        s.append(f'body {{ max-width: {lebar:g}pt; }}')
        s.append('@page {{ size: {:g}pt {:g}pt; margin: {:g}pt {:g}pt {:g}pt {:g}pt; }}'.format(h['lebar'], h['tinggi'], *(h[k] for k in SISI)))
    for sisi, h in g.tepi.items():
        w = {'atas': 'top', 'bawah': 'bottom'}[sisi]
        for letak, teks in zip(('left', 'center', 'right'), h['teks']):
            if teks:
                isi = ' counter(page) '.join('"' + re.sub(r'(["\\\\])', r'\\\1', x).replace('<', '\\3C ') + '"' for x in teks.split(HAL))
                s.append(f'@page {{ @{w}-{letak} {{ content: {isi}; {_css_huruf(h)}; white-space: nowrap; }} }}')
                if not h['awal']:
                    s.append(f'@page :first {{ @{w}-{letak} {{ content: none; }} }}')
    s.append(f'@media print {{ body {{ max-width: none; font-size: {g.dasar().get("besar", 11):g}pt; }} }}')
    return '\n'.join(s).replace('.gp { white-space: pre-wrap; }', '')


TINGGI = 1.107      # tinggi satu baris huruf (naik + turun) dalam em


class _KeTypst:
    GANTI = {'times new roman': 'Tinos', 'times': 'Tinos', 'arial': 'Arimo', 'helvetica': 'Arimo', 'liberation sans': 'Arimo', 'liberation serif': 'Tinos',
             'calibri': 'Carlito', 'courier new': 'Cousine', 'courier': 'Cousine', 'cambria': 'Caladea', 'georgia': 'Tinos'}

    def __init__(self, g):
        self.g, self.dasar = g, g.dasar()

    @classmethod
    def nama(cls, n):
        return cls.GANTI.get(n.lower()) or {'serif': 'Tinos', 'monospace': 'Cousine'}.get(_golongan(n), 'Arimo')

    def _teks(self, h):
        a = [f'font: "{self.nama(h["huruf"])}"'] if h.get('huruf') else []
        a += [f'size: {h["besar"]:g}pt'] if h.get('besar') else []
        a += [f'fill: rgb("#{h["warna"]}")'] if h.get('warna') else []
        a += ['style: "italic"'] if h.get('miring') else []
        a += [f'weight: "{"bold" if h["tebal"] else "regular"}"'] if 'tebal' in h else []
        return ', '.join(a)

    def huruf(self, h, isi, judul):
        r = lambda t: {'t': 'RawInline', 'siap': True, 'c': ['typst', t]}
        a = self._teks({k: v for k, v in h.items() if judul or self.dasar.get(k) != v})
        if h.get('sorot'):
            isi = [r(f'#highlight(fill: rgb("#{h["sorot"]}"))['), *isi, r(']')]
        return [r(f'#text({a})['), *isi, r(']')] if a else isi

    def paragraf(self, p, b):
        r = lambda t: {'t': 'RawBlock', 'siap': True, 'c': ['typst', t]}
        # jarak ditulis sebagai isian blok, karena jarak antarblok Typst hilang di tepi sel dan halaman
        sela = f'{p["pas"]:g}pt - {TINGGI}em' if p.get('pas') else f'{max(0, 1.15 * (p.get("baris") or 1) - TINGGI):.3g}em'
        kiri = max(0, p.get('kiri', 0) + min(0, p.get('awal', 0)))
        a = ['above: 0pt', 'below: 0pt', 'width: 100%', f'inset: (top: {max(0, p.get("atas", 0)):g}pt, bottom: {max(0, p.get("bawah", 0)):g}pt + {sela}, left: {kiri:g}pt, right: {max(0, p.get("kanan", 0)):g}pt)']
        if p.get('latar'):
            a.append(f'fill: rgb("#{p["latar"]}")')
        par = [f'justify: {"true" if p.get("rata") == "justify" else "false"}']
        par.append(f'leading: {sela}')
        if (w := p.get('awal', 0)) > 0:
            par.append(f'first-line-indent: (amount: {w:g}pt, all: true)')
        elif w < 0:
            par.append(f'hanging-indent: {-w:g}pt')
        rata = {'center': 'center', 'right': 'right'}.get(p.get('rata'), 'left')
        buka = (f'#block({", ".join(a)})[#set par({", ".join(par)}); #set align({rata}); #show heading: set block(above: 0pt, below: 0pt)')
        return ([r('#pagebreak(weak: true)')] if p.get('halaman') else []) + [r(buka), {**b, 't': 'Para'} if b['t'] == 'Plain' else b, r(']')]

    def sel(self, h, attr):
        a = [['typst:fill', f'rgb("#{h["latar"]}")' if h.get('latar') else 'none']]
        if 'garis' in h:
            sisi = ', '.join(f'{n}: ' + (f'{l:g}pt + rgb("#{w}")' if l else 'none') for k, n in zip(SISI, ('top', 'right', 'bottom', 'left')) for l, w in [h['garis'][k]])
            a.append(['typst:stroke', f'({sisi})'])
        if h.get('isi'):
            a.append(['typst:inset', '(' + ', '.join(f'{n}: {v:g}pt' for v, n in zip(h['isi'], ('top', 'right', 'bottom', 'left'))) + ')'])
        return [attr[0], attr[1], attr[2] + a]


def awalan_typst(g):
    h, d = g.halaman, _KeTypst(g)
    s = []
    if h:
        s.append('#set page(width: {:g}pt, height: {:g}pt, margin: (top: {:g}pt, right: {:g}pt, bottom: {:g}pt, left: {:g}pt))'.format(
            h['lebar'], h['tinggi'], *(h[k] for k in SISI)))
    if a := d._teks(d.dasar):
        s.append(f'#set text({a})')
    for sisi, h in g.tepi.items():
        aman = lambda x: '#' + json.dumps(x, ensure_ascii=False) + ';' if x else ''
        kolom = ', '.join('[' + '#counter(page).display();'.join(aman(x) for x in b.split(HAL)) + ']' for b in h['teks'])
        isi = f'[#set text({d._teks({k: h[k] for k in ("huruf", "besar", "warna") if k in h})}); #grid(columns: (auto, 1fr, auto), align: (left, center, right), {kolom})]'
        nama = {'atas': 'header', 'bawah': 'footer'}[sisi]
        s.append(f'#set page({nama}: context {{ if {"true" if h["awal"] else "here().page() > 1"} {isi} }})')
    s.append('#set text(top-edge: "ascender", bottom-edge: "descender")\n#set list(spacing: 0pt)\n#set enum(spacing: 0pt)')
    s.append('#show heading: set text(size: 1em)\n#set table(stroke: none, inset: (x: 5.4pt, y: 2pt))')
    return '\n'.join(s) + '\n'


class _KeRtf:
    def __init__(self, g):
        self.g = g
        g.rtf_huruf, g.rtf_warna = [], []

    def _ke(self, daftar, v):
        if v not in daftar:
            daftar.append(v)
        return daftar.index(v)

    def huruf(self, h, isi, judul):
        r = lambda t: {'t': 'RawInline', 'siap': True, 'c': ['rtf', t]}
        s = ''
        if h.get('huruf'):
            s += f'\\f{50 + self._ke(self.g.rtf_huruf, h["huruf"])}'
        if h.get('besar'):
            s += f'\\fs{round(h["besar"] * 2)}'
        if h.get('warna'):
            s += f'\\cf{{W{self._ke(self.g.rtf_warna, h["warna"])}}}'
        if h.get('sorot'):
            s += f'\\chcbpat{{W{self._ke(self.g.rtf_warna, h["sorot"])}}}'
        if 'tebal' in h:
            s += '\\b' if h['tebal'] else '\\b0'
        if h.get('miring'):
            s += '\\i'
        s = re.sub(r'\{W(\d+)\}', lambda m: f'9{int(m[1]):03d}9', s)       # nomor sementara, diganti di terapkan()
        return [r('{' + s + ' '), *isi, r('}')] if s else isi

    def paragraf(self, p, b):
        s = {'left': '\\ql', 'right': '\\qr', 'center': '\\qc', 'justify': '\\qj'}.get(p.get('rata'), '')
        for k, n in (('kiri', 'li'), ('kanan', 'ri'), ('awal', 'fi'), ('atas', 'sb'), ('bawah', 'sa')):
            if k in p or k in ('atas', 'bawah'):
                s += f'\\{n}{round(p.get(k, 0) * 20)}'
        if p.get('baris'):
            s += f'\\sl{round(p["baris"] * 240)}\\slmult1'
        elif p.get('pas'):
            s += f'\\sl-{round(p["pas"] * 20)}\\slmult0'
        if p.get('halaman'):
            s += '\\pagebb'
        if p.get('latar'):
            s += f'\\cbpat9{self._ke(self.g.rtf_warna, p["latar"]):03d}9'
        x = {'t': 'RawInline', 'siap': True, 'c': ['rtf', s + ' ']}
        return [{**b, 'c': [*b['c'][:2], [x, *b['c'][2]]] if b['t'] == 'Header' else [x, *b['c']]}]

    def sel(self, h, attr):
        return attr

    def isi_sel(self, n, isi):
        x = {'t': 'RawInline', 'siap': True, 'c': ['rtf', f'@SEL{n}@']}
        if isi and isi[0]['t'] in ('Para', 'Plain'):
            return [{**isi[0], 'c': [x, *isi[0]['c']]}, *isi[1:]]
        return [{'t': 'Plain', 'c': [x]}, *isi]


def terapkan(ke, path, g):
    """Terapkan gaya langsung ke file jadi (docx, odt, rtf)."""
    {'docx': _jadi_docx, 'odt': _jadi_odt, 'rtf': _jadi_rtf}[ke](path, g)


def _tepi_rtf(g):
    s = ''
    kanan = round((g.halaman['lebar'] - g.halaman['kiri'] - g.halaman['kanan']) * 20)
    aman = lambda x: ''.join(c if ord(c) < 128 and c not in '\\{}' else f'\\u{ord(c)}?' for c in x)
    for sisi, h in g.tepi.items():
        teks = '\\tab '.join('{\\chpgn}'.join(aman(x) for x in b.split(HAL)) for b in h['teks'])
        s += '\n{\\' + {'atas': 'header', 'bawah': 'footer'}[sisi] + f'\\pard\\tqc\\tx{kanan // 2}\\tqr\\tx{kanan}\\fs{round(h.get("besar", 10) * 2)} {teks}\\par}}'
        s += '' if h['awal'] else '\\titlepg'
    return s


def _jadi_rtf(path, g):
    t = path.read_text(encoding='utf-8')
    asal = re.search(r'\{\\colortbl([^{}]*)\}', t)
    mulai = asal[1].count(';') if asal else 1

    def sel(m):
        blok, nomor = m[0], [int(x) for x in re.findall(r'@SEL(\d+)@', m[0])]
        letak = re.findall(r'\\cellx-?\d+', blok)
        if len(nomor) == len(letak):
            it = iter(nomor)

            def ganti(x):
                h, s = g.daftar[next(it)], ''
                for k, n in zip(SISI, 'trbl'):
                    l, w = h.get('garis', {}).get(k, (0, ''))
                    if l:
                        s += f'\\clbrdr{n}\\brdrs\\brdrw{round(l * 20)}\\brdrcf{mulai + warna(w)}'
                if h.get('isi'):
                    a, k, b, l = (round(v * 20) for v in h['isi'])
                    s += f'\\clpadt{l}\\clpadft3\\clpadr{k}\\clpadfr3\\clpadb{b}\\clpadfb3\\clpadl{a}\\clpadfl3'
                if h.get('latar'):
                    s += f'\\clcbpat{mulai + warna(h["latar"])}'
                return s + x[0]
            blok = re.sub(r'(?:\\clbrdr[tlbr]\\brdrs)*\\cellx-?\d+', ganti, blok)
        return blok

    def warna(w):
        if w not in g.rtf_warna:
            g.rtf_warna.append(w)
        return g.rtf_warna.index(w)
    t = re.sub(r'\\trowd.*?\\row\b', sel, t, flags=re.S)
    t = re.sub(r'@SEL\d+@', '', t)
    t = re.sub(r'(\\row\}\s*(?:\}\s*)?)\{\\pard[^{}]*\\par\}', r'\1', t)       # paragraf kosong setelah tabel
    t = re.sub(r'\\par\}(\s*)\\cell(?![a-z])', r'\\cell}\1', t)
    t = re.sub(r'(\\(?:cf|chcbpat|cbpat))9(\d{3})9(?!\d)', lambda m: f'{m[1]}{mulai + int(m[2])}', t)
    aman = lambda s: ''.join(c if ord(c) < 128 and c not in '\\{};' else f'\\u{ord(c)}?' for c in s)
    huruf = ''.join(f'{{\\f{50 + n}\\fnil {aman(h)};}}' for n, h in enumerate(g.rtf_huruf))
    tabel = ''.join(f'\\red{int(w[:2], 16)}\\green{int(w[2:4], 16)}\\blue{int(w[4:], 16)};' for w in g.rtf_warna)
    if (i := t.find('{\\fonttbl')) >= 0:
        j, dalam = i, 0
        while True:
            dalam += {'{': 1, '}': -1}.get(t[j], 0)
            if not dalam:
                break
            j += 1
        t = t[:j] + huruf + t[j:]
    if asal:
        t = t.replace(asal[0], '{\\colortbl' + asal[1] + tabel + '}', 1)
    if (h := g.halaman) and '{\\colortbl' in t:
        u = '\\paperw{}\\paperh{}\\margt{}\\margr{}\\margb{}\\margl{}'.format(*(round(h[k] * 20) for k in ('lebar', 'tinggi', *SISI)))
        i = t.index('}', t.index('{\\colortbl')) + 1
        t = t[:i] + '\n' + u + _tepi_rtf(g) + t[i:]
    path.write_text(tanpa_tanda(t), encoding='utf-8')


URUT_P = ('pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs suppressAutoHyphens kinsoku wordWrap '
          'overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc '
          'textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange').split()
URUT_R = ('rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid vanish webHidden color spacing w kern '
          'position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath').split()
URUT_C = 'cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar textDirection tcFitText vAlign hideMark'.split()


def _pasang(e, urut, nama, **atribut):
    """Pasang anak elemen Word pada urutan yang diwajibkan skemanya."""
    lama = _w(e, nama)
    if lama is not None:
        e.remove(lama)
    x = etree.Element(f'{{{W}}}{nama}')
    for k, v in atribut.items():
        x.set(f'{{{W}}}{k}', str(v))
    n = urut.index(nama)
    i = next((i for i, c in enumerate(e) if (t := _nama_w(c)) in urut and urut.index(t) > n), len(e))
    e.insert(i, x)
    return x


def _nama_w(e):
    return e.tag.rpartition('}')[2] if isinstance(e.tag, str) else ''


def _rpr_docx(r, h):
    pr = _w(r, 'rPr')
    if pr is None:
        pr = etree.Element(f'{{{W}}}rPr')
        r.insert(0, pr)
    if h.get('huruf'):
        _pasang(pr, URUT_R, 'rFonts', ascii=h['huruf'], hAnsi=h['huruf'], cs=h['huruf'], eastAsia=h['huruf'])
    if h.get('besar'):
        for n in ('sz', 'szCs'):
            _pasang(pr, URUT_R, n, val=round(h['besar'] * 2))
    if h.get('warna'):
        _pasang(pr, URUT_R, 'color', val=h['warna'])
    if h.get('sorot'):
        _pasang(pr, URUT_R, 'shd', val='clear', color='auto', fill=h['sorot'])
    if 'tebal' in h:
        _pasang(pr, URUT_R, 'b', val=int(h['tebal']))
    if 'miring' in h:
        _pasang(pr, URUT_R, 'i', val=int(h['miring']))


def _jadi_docx(path, g):
    with zipfile.ZipFile(path) as z:
        akar = etree.fromstring(z.read('word/document.xml'), XML_AMAN)
        gaya = etree.fromstring(z.read('word/styles.xml'), XML_AMAN)
        kaki = etree.fromstring(z.read('word/footnotes.xml'), XML_AMAN) if 'word/footnotes.xml' in z.namelist() else None
    d = g.dasar()
    for induk in (_w(gaya, 'docDefaults', 'rPrDefault'), next((s for s in gaya.iter(f'{{{W}}}style') if _wa(s, 'styleId') == 'Normal'), None)):
        if induk is not None and d:
            _rpr_docx(induk, d) if _w(induk, 'rPr') is not None or induk.tag.endswith('Default') else None
    for a in (akar, kaki):
        if a is None:
            continue
        for p in list(a.iter(f'{{{W}}}p')):
            _paragraf_docx(p, g)
    if (h := g.halaman) and (s := next(akar.iter(f'{{{W}}}sectPr'), None)) is not None:
        for n in ('pgSz', 'pgMar'):
            if (x := _w(s, n)) is not None:
                s.remove(x)
        t = lambda k: str(round(h[k] * 20))
        i = next((i + 1 for i, c in reversed(list(enumerate(s))) if _nama_w(c) in ('headerReference', 'footerReference', 'footnotePr', 'endnotePr', 'type')), 0)
        uk, mg = etree.Element(f'{{{W}}}pgSz'), etree.Element(f'{{{W}}}pgMar')
        uk.set(f'{{{W}}}w', t('lebar')), uk.set(f'{{{W}}}h', t('tinggi'))
        if h['lebar'] > h['tinggi']:
            uk.set(f'{{{W}}}orient', 'landscape')
        for k, n in zip(SISI, ('top', 'right', 'bottom', 'left')):
            mg.set(f'{{{W}}}{n}', t(k))
        for n, v in (('header', '708'), ('footer', '708'), ('gutter', '0')):
            mg.set(f'{{{W}}}{n}', v)
        s.insert(i, mg), s.insert(i, uk)
    ganti = {'word/document.xml': akar, 'word/styles.xml': gaya, **({'word/footnotes.xml': kaki} if kaki is not None else {})}
    baru = path.with_name('.jadi' + path.suffix)
    _salin_zip(path, baru, {k: etree.tostring(v, xml_declaration=True, encoding='UTF-8', standalone=True) for k, v in ganti.items()})
    baru.replace(path)


def _paragraf_docx(p, g):
    ruang = '{http://www.w3.org/XML/1998/namespace}space'
    kini = None
    for r in list(p.iter(f'{{{W}}}r')):
        bagian = []                     # potongan run: (gaya, [anak])
        for c in list(r):
            if c.tag == f'{{{W}}}rPr':
                continue
            if c.tag != f'{{{W}}}t':
                bagian.append((kini, c))
                continue
            for b in _pecah(c.text or ''):
                if isinstance(b, str):
                    t = etree.Element(c.tag)
                    t.text = b
                    t.set(ruang, 'preserve')
                    bagian.append((kini, t))
                elif b[0] == HURUF:
                    kini = b[1]
                elif b[0] == TUTUP:
                    kini = None
                elif b[0] == PARAGRAF:
                    _ppr_docx(p, g.daftar[b[1]])
                elif (tc := next(p.iterancestors(f'{{{W}}}tc'), None)) is not None:
                    _tcpr_docx(tc, g.daftar[b[1]])
        if len({n for n, _ in bagian}) <= 1 and not any('\ueea2' in (c.text or '') or TUTUP in (c.text or '') for c in r.iter(f'{{{W}}}t')):
            if bagian and bagian[0][0] is not None:
                _rpr_docx(r, g.daftar[bagian[0][0]])
            continue
        induk, rp, letak = r.getparent(), _w(r, 'rPr'), r.getparent().index(r)
        induk.remove(r)
        lalu = object()
        for n, c in bagian:
            if n != lalu:
                baru = etree.Element(r.tag)
                if rp is not None:
                    baru.append(copy.deepcopy(rp))
                if n is not None:
                    _rpr_docx(baru, g.daftar[n])
                induk.insert(letak, baru)
                letak, lalu = letak + 1, n
            baru.append(c)


def _ppr_docx(p, h):
    pr = _w(p, 'pPr')
    if pr is None:
        pr = etree.Element(f'{{{W}}}pPr')
        p.insert(0, pr)
    t = lambda v: round(v * 20)
    if h.get('halaman'):
        _pasang(pr, URUT_P, 'pageBreakBefore')
    if h.get('latar'):
        _pasang(pr, URUT_P, 'shd', val='clear', color='auto', fill=h['latar'])
    jarak = {'before': t(max(0, h.get('atas', 0))), 'after': t(max(0, h.get('bawah', 0)))}
    if h.get('baris'):
        jarak.update(line=round(h['baris'] * 240), lineRule='auto')
    elif h.get('pas'):
        jarak.update(line=t(h['pas']), lineRule='exact')
    _pasang(pr, URUT_P, 'spacing', **jarak)
    if _w(pr, 'numPr') is None and any(k in h for k in ('kiri', 'kanan', 'awal')):
        a = h.get('awal', 0)
        _pasang(pr, URUT_P, 'ind', left=t(h.get('kiri', 0)), right=t(h.get('kanan', 0)), **({'hanging': t(-a)} if a < 0 else {'firstLine': t(a)}))
    if h.get('rata'):
        _pasang(pr, URUT_P, 'jc', val={'justify': 'both'}.get(h['rata'], h['rata']))


def _tcpr_docx(tc, h):
    pr = _w(tc, 'tcPr')
    if pr is None:
        pr = etree.Element(f'{{{W}}}tcPr')
        tc.insert(0, pr)
    if 'garis' in h:
        b = _pasang(pr, URUT_C, 'tcBorders')
        for k, n in (('atas', 'top'), ('kiri', 'left'), ('bawah', 'bottom'), ('kanan', 'right')):
            l, w = h['garis'][k]
            x = etree.SubElement(b, f'{{{W}}}{n}')
            for a, v in (('val', 'single'), ('sz', max(2, round(l * 8))), ('space', 0), ('color', w)) if l else (('val', 'nil'),):
                x.set(f'{{{W}}}{a}', str(v))
    if h.get('latar'):
        _pasang(pr, URUT_C, 'shd', val='clear', color='auto', fill=h['latar'])
    if h.get('isi'):
        m = _pasang(pr, URUT_C, 'tcMar')
        for n, v in zip(('top', 'left', 'bottom', 'right'), (h['isi'][0], h['isi'][3], h['isi'][2], h['isi'][1])):
            x = etree.SubElement(m, f'{{{W}}}{n}')
            x.set(f'{{{W}}}w', str(round(v * 20))), x.set(f'{{{W}}}type', 'dxa')
    if h.get('tegak') in ('top', 'center', 'bottom'):
        _pasang(pr, URUT_C, 'vAlign', val=h['tegak'])


def _jadi_odt(path, g):
    with zipfile.ZipFile(path) as z:
        akar = etree.fromstring(z.read('content.xml'), XML_AMAN)
        gaya = etree.fromstring(z.read('styles.xml'), XML_AMAN)
    N = {**gaya.nsmap, **akar.nsmap}
    q = lambda n: '{%s}%s' % (N[n.split(':')[0]], n.split(':')[1])
    otomatis = next(akar.iter(q('office:automatic-styles')))
    muka = next(akar.iter(q('office:font-face-decls')), None)
    asal = {(s.get(q('style:family')), s.get(q('style:name'))): s for s in otomatis.iter(q('style:style'))}
    ada, kenal = {}, set()

    def nama_gaya(keluarga, induk, isi, bagian):
        kunci = (keluarga, induk, json.dumps(isi, sort_keys=True))
        if kunci not in ada:
            n = ada[kunci] = f'G{len(ada) + 1}'
            s = etree.SubElement(otomatis, q('style:style'))
            s.set(q('style:name'), n), s.set(q('style:family'), keluarga)
            lama = asal.get((keluarga, induk))
            if lama is not None:                # gaya otomatis tidak boleh menjadi induk, jadi isinya disalin
                if lama.get(q('style:parent-style-name')):
                    s.set(q('style:parent-style-name'), lama.get(q('style:parent-style-name')))
                for c in lama:
                    s.append(copy.deepcopy(c))
            elif induk:
                s.set(q('style:parent-style-name'), induk)
            e = s.find(q(bagian))
            if e is None:
                e = etree.Element(q(bagian))
                s.insert(0 if 'paragraph' in bagian else len(s), e)
            for k, v in isi.items():
                e.set(q(k), v)
        return ada[kunci]

    def huruf(h):
        a = {}
        if h.get('huruf'):
            if muka is not None and h['huruf'] not in kenal:
                kenal.add(h['huruf'])
                f = etree.SubElement(muka, q('style:font-face'))
                f.set(q('style:name'), h['huruf']), f.set(q('svg:font-family'), f"'{h['huruf']}'")
            a['style:font-name'] = h['huruf']
        for k, n, f in (('besar', 'fo:font-size', '{:g}pt'), ('warna', 'fo:color', '#{}'), ('sorot', 'fo:background-color', '#{}')):
            if h.get(k):
                a[n] = f.format(h[k])
        if 'tebal' in h:
            a['fo:font-weight'] = 'bold' if h['tebal'] else 'normal'
        if 'miring' in h:
            a['fo:font-style'] = 'italic' if h['miring'] else 'normal'
        return a

    def paragraf(p, h, butir):
        a = {'fo:margin-top': f'{max(0, h.get("atas", 0)):g}pt', 'fo:margin-bottom': f'{max(0, h.get("bawah", 0)):g}pt'}
        if h.get('rata'):
            a['fo:text-align'] = {'left': 'start', 'right': 'end'}.get(h['rata'], h['rata'])
        if not butir:
            for k, n in (('kiri', 'fo:margin-left'), ('kanan', 'fo:margin-right'), ('awal', 'fo:text-indent')):
                a[n] = f'{h.get(k, 0):g}pt'
        if h.get('baris') or h.get('pas'):
            a['fo:line-height'] = f'{h["baris"] * 100:.0f}%' if h.get('baris') else f'{h["pas"]:g}pt'
        if h.get('latar'):
            a['fo:background-color'] = '#' + h['latar']
        if h.get('halaman'):
            a['fo:break-before'] = 'page'
        p.set(q('text:style-name'), nama_gaya('paragraph', p.get(q('text:style-name')), a, 'style:paragraph-properties'))

    def sel(p, h):
        c = next((x for x in p.iterancestors() if x.tag == q('table:table-cell')), None)
        if c is None:
            return
        a = {'fo:background-color': '#' + h['latar']} if h.get('latar') else {}
        if 'garis' in h:
            for k, n in zip(SISI, ('top', 'right', 'bottom', 'left')):
                l, w = h['garis'][k]
                a[f'fo:border-{n}'] = f'{l:g}pt solid #{w}' if l else 'none'
        if h.get('tegak'):
            a['style:vertical-align'] = {'center': 'middle'}.get(h['tegak'], h['tegak'])
        if h.get('isi'):
            a.update({f'fo:padding-{n}': f'{v:g}pt' for v, n in zip(h['isi'], ('top', 'right', 'bottom', 'left'))})
        else:
            a['fo:padding'] = '2pt'
        c.set(q('table:style-name'), nama_gaya('table-cell', None, a, 'style:table-cell-properties'))

    for p in list(akar.iter(q('text:p'), q('text:h'))):
        butir = any(x.tag == q('text:list-item') for x in p.iterancestors())
        kini = [None]

        def potong(teks):
            """Hasil: (teks sebelum span pertama, [span, ...]) dengan sisa teks di tail."""
            depan, isi = '', []
            for b in _pecah(teks):
                if isinstance(b, str):
                    if kini[0] is not None and (a := huruf(g.daftar[kini[0]])):
                        s = etree.Element(q('text:span'))
                        s.set(q('text:style-name'), nama_gaya('text', None, a, 'style:text-properties'))
                        s.text = b
                        isi.append(s)
                    elif isi:
                        isi[-1].tail = (isi[-1].tail or '') + b
                    else:
                        depan += b
                elif b[0] == HURUF:
                    kini[0] = b[1]
                elif b[0] == TUTUP:
                    kini[0] = None
                elif b[0] == PARAGRAF:
                    paragraf(p, g.daftar[b[1]], butir)
                else:
                    sel(p, g.daftar[b[1]])
            return depan, isi

        def jalan(e):
            anak = list(e)
            if e.text:
                e.text, isi = potong(e.text)
                for i, s in enumerate(isi):
                    e.insert(i, s)
            for c in anak:
                if c.tag not in (q('text:note'), q('draw:frame')):
                    jalan(c)
                if c.tail:
                    c.tail, isi = potong(c.tail)
                    i = e.index(c) + 1
                    for k, s in enumerate(isi):
                        e.insert(i + k, s)
        jalan(p)
    if h := g.halaman:
        for e in gaya.iter(q('style:page-layout-properties')):
            for k in [k for k in e.attrib if k.rpartition('}')[2].startswith('margin')]:
                del e.attrib[k]
            e.set(q('fo:page-width'), f'{h["lebar"]:g}pt'), e.set(q('fo:page-height'), f'{h["tinggi"]:g}pt')
            for k, n in zip(SISI, ('top', 'right', 'bottom', 'left')):
                e.set(q(f'fo:margin-{n}'), f'{h[k]:g}pt')
    for mp in gaya.iter(q('style:master-page')):
        for sisi, nama in (('atas', 'style:header'), ('bawah', 'style:footer')):
            for lama in mp.findall(q(nama)):
                mp.remove(lama)
            if not (h := g.tepi.get(sisi)):
                continue
            e = etree.Element(q(nama))
            mp.insert(0 if sisi == 'atas' else len(mp.findall(q('style:header'))), e)
            x = etree.SubElement(e, q('text:p'))
            x.set(q('text:style-name'), 'TepiHalaman')
            ujung = None
            for n, b in enumerate(h['teks']):
                if n:
                    ujung = etree.SubElement(x, q('text:tab'))
                for i, y in enumerate(b.split(HAL)):
                    if i:
                        ujung = etree.SubElement(x, q('text:page-number'))
                        ujung.set(q('text:select-page'), 'current')
                    if ujung is None:
                        x.text = (x.text or '') + y
                    else:
                        ujung.tail = (ujung.tail or '') + y
    if g.tepi and g.halaman:
        s = etree.SubElement(next(gaya.iter(q('office:automatic-styles'))), q('style:style'))
        s.set(q('style:name'), 'TepiHalaman'), s.set(q('style:family'), 'paragraph')
        ts = etree.SubElement(etree.SubElement(s, q('style:paragraph-properties')), q('style:tab-stops'))
        lebar = g.halaman['lebar'] - g.halaman['kiri'] - g.halaman['kanan']
        for l, j in ((lebar / 2, 'center'), (lebar, 'right')):
            k = etree.SubElement(ts, q('style:tab-stop'))
            k.set(q('style:position'), f'{l:g}pt'), k.set(q('style:type'), j)
        k = etree.SubElement(s, q('style:text-properties'))
        k.set(q('fo:font-size'), f'{next(iter(g.tepi.values())).get("besar", 10):g}pt')
    baru = path.with_name('.jadi' + path.suffix)
    _salin_zip(path, baru, {'content.xml': etree.tostring(akar, xml_declaration=True, encoding='UTF-8'),
                            'styles.xml': etree.tostring(gaya, xml_declaration=True, encoding='UTF-8')})
    baru.replace(path)
