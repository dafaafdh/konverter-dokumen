"""Gambar ikon website: lembar dokumen putih di atas kotak biru."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1020
u = S / 34
BIRU = '#1B56C4'
img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((0, 0, S - 1, S - 1), 9 * u, fill=BIRU)
d.polygon([(x * u, y * u) for x, y in ((9, 8), (19, 8), (25, 14), (25, 26), (9, 26))], fill='#FFFFFF')
d.polygon([(x * u, y * u) for x, y in ((19, 8), (25, 14), (19, 14))], fill='#A9C4F5')
for y, kanan in ((17.5, 21.5), (21.5, 18.5)):
    d.line([(12.5 * u, y * u), (kanan * u, y * u)], fill=BIRU, width=int(2 * u))
img.save(Path(__file__).with_name('ikon.ico'), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
img.resize((256, 256), Image.LANCZOS).save(Path(__file__).with_name('ikon.png'))
