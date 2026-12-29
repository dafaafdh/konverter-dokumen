"""Tampilan dokumen (huruf, warna, perataan, tabel, halaman) harus ikut ke format tujuan."""
import re
import sys
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH as RATA
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2])]
import dokumen  # noqa: E402
import gaya  # noqa: E402

pytestmark = pytest.mark.skipif(not dokumen.PANDOC, reason='perlu Pandoc')
KE = ['docx', 'odt', 'html', 'epub', 'rtf'] + (['pdf'] if dokumen.EDGE else [])
WARNA = ('1F7A4D', 'C00000', 'FFF200')


class Bar:
    def reset(self, total=0): pass
    def update(self, n): pass
    def cek(self): pass


def _isian(e, warna):
    s = OxmlElement('w:shd')
    s.set(qn('w:val'), 'clear'), s.set(qn('w:fill'), warna)
    e.append(s)


def _contoh(path):
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height, s.left_margin = Cm(21), Cm(29.7), Cm(4)
    d.styles['Normal'].font.name, d.styles['Normal'].font.size = 'Times New Roman', Pt(12)
    s.footer.paragraphs[0].text = 'Kaki contoh'
    h = d.add_heading('Judul Hijau', 1)
    h.runs[0].font.color.rgb = RGBColor(0x1F, 0x7A, 0x4D)
    p = d.add_paragraph('Paragraf rata kanan kiri dengan baris pertama menjorok. ' * 4)
    p.alignment, p.paragraph_format.first_line_indent, p.paragraph_format.left_indent = RATA.JUSTIFY, Cm(1.25), Cm(1)
    p = d.add_paragraph('Teks ')
    r = p.add_run('merah')
    r.font.color.rgb, r.font.size = RGBColor(0xC0, 0, 0), Pt(17)
    r = p.add_run(' Courier')
    r.font.name = 'Courier New'
    _isian(p.add_run(' sorot')._r.get_or_add_rPr(), 'FFF200')
    t = d.add_table(2, 2)
    t.style = 'Table Grid'
    for i, x in enumerate(('Nama', 'Nilai')):
        t.cell(0, i).text = x
        _isian(t.cell(0, i)._tc.get_or_add_tcPr(), '1F7A4D')
        t.cell(1, i).text = ('Andi', '90')[i]
    d.add_paragraph('Halaman dua').paragraph_format.page_break_before = True
    d.save(path)


def _ubah(asal, ke, keluar):
    keluar.mkdir(exist_ok=True)
    dokumen.buat(ke, keluar / 'teks.md')(asal, keluar, Bar(), True, False)
    return keluar / f'{asal.stem}.{ke}', (keluar / 'teks.md').read_text(encoding='utf-8')


def _isi(p):
    if p.suffix == '.pdf':
        import pymupdf
        d = pymupdf.open(p)
        hasil = [f"{s['font']} {s['size']:.0f}pt {s['color']:06X} {s['text']}" for h in d for b in h.get_text('dict')['blocks']
                 for l in b.get('lines', []) for s in l['spans']]
        hasil += ['%02X%02X%02X' % tuple(round(c * 255) for c in g['fill']) for h in d for g in h.get_drawings() if g.get('fill')]
        return '\n'.join(hasil)
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            return ' '.join(z.read(n).decode('utf-8', 'replace') for n in z.namelist() if n.endswith(('.xml', '.xhtml', '.css')))
    return p.read_text(encoding='utf-8')


def _periksa(p, teks, warna=WARNA):
    isi = _isi(p)
    for w in warna:
        cari = w if p.suffix != '.rtf' else '\\RED%d\\GREEN%d\\BLUE%d;' % tuple(int(w[i:i + 2], 16) for i in (0, 2, 4))
        assert cari in isi.upper(), f'{p.suffix}: warna {w} hilang'
    assert 'COURIER' in isi.upper()
    assert p.suffix == '.pdf' or re.search(r'justify|"both"|\\qj', isi)
    for x in (isi, teks):
        assert not gaya.TANDA.search(x) and '@SEL' not in x
    assert 'Judul Hijau' in teks and 'Andi' in teks


def test_gaya_ikut_ke_semua_format_dan_kembali(tmp_path):
    asal = tmp_path / 'contoh.docx'
    _contoh(asal)
    for ke in [k for k in KE if k != 'docx']:
        p, teks = _ubah(asal, ke, tmp_path / ke)
        _periksa(p, teks)
        if ke in ('odt', 'rtf', 'pdf'):
            assert 'Kaki contoh' in _isi(p)
        if ke == 'pdf':
            import pymupdf
            assert pymupdf.open(p).page_count == 2
            continue
        p, teks = _ubah(p, 'docx', tmp_path / f'{ke}-docx')
        _periksa(p, teks)


@pytest.mark.skipif(not dokumen.EDGE, reason='perlu Edge untuk membuat PDF contoh')
def test_pdf_ke_word_membawa_tampilan(tmp_path):
    asal = tmp_path / 'contoh.docx'
    _contoh(asal)
    pdf, _ = _ubah(asal, 'pdf', tmp_path / 'a')
    p, teks = _ubah(pdf, 'docx', tmp_path / 'b')
    _periksa(p, teks, ('1F7A4D', 'C00000'))
    d = Document(p)
    assert d.tables and abs(d.sections[0].page_width.cm - 21) < 0.1
    assert any(r.font.size == Pt(17) for q in d.paragraphs for r in q.runs if 'merah' in r.text)


def test_hasil_scan_kembali_ke_cara_lama(tmp_path):
    import pymupdf
    d = pymupdf.open()
    d.new_page()
    d.save(tmp_path / 'scan.pdf')
    assert dokumen._tata_pdf(tmp_path / 'scan.pdf', tmp_path / 'x.docx', tmp_path, Bar()) is False


def test_nilai_gaya_asing_dibuang():
    g = gaya.Gaya()
    g.tanda(gaya.PARAGRAF, {'rata': 'left;background:url(http://x)', 'kiri': 3})
    assert g.daftar == [{'kiri': 3}]


def test_file_yang_sudah_ada_tidak_dipakai_ulang(tmp_path):
    (tmp_path / 'a.md').write_text('# Baru', encoding='utf-8')
    (tmp_path / 'k').mkdir()
    (tmp_path / 'k' / 'a.html').write_text('lama', encoding='utf-8')
    p, _ = _ubah(tmp_path / 'a.md', 'html', tmp_path / 'k')
    assert 'Baru' in p.read_text(encoding='utf-8')
