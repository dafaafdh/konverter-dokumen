# Konverter Dokumen

Mengubah banyak dokumen sekaligus ke format lain, langsung di komputer sendiri (Windows). Ada website lokal untuk semua format, versi web yang berjalan penuh di browser, dan skrip terminal khusus PDF dan IPYNB ke Markdown.

**Pakai langsung di browser: https://dafaafdh.github.io/konverter-dokumen/**

![Empat dokumen di antrean, siap diubah ke Markdown](docs/tampilan-antrean.png)

| Masuk | Keluar |
|-------|--------|
| PDF, IPYNB, DOCX, ODT, EPUB, RTF, HTML, MD, TXT | Markdown, Word (DOCX), PDF, HTML, teks polos, ODT, EPUB, RTF |

## Website lokal

Klik dua kali `Buka Website.bat`. Browser terbuka di `http://localhost:8765`. Biarkan jendela hitamnya terbuka selama dipakai, dan tutup kalau sudah selesai. Saat pertama kali dibuka di komputer baru, `.bat` ini memasang kebutuhannya dulu (perlu Python 3.13 dan internet).

1. Tarik banyak file atau folder sekaligus ke halaman, atau tekan **Pilih file** / **Pilih folder**. File juga bisa ditempel dengan Ctrl+V.
2. Pilih **Format tujuan** dan pengaturannya, lalu tekan **Ubah file**.
3. Tekan **Unduh … hasil** untuk semuanya, **Unduh ZIP** untuk satu folder, atau nama filenya untuk membaca. Hasil lama ada di halaman **Hasil**.

![Hasil konversi dibaca langsung di halaman](docs/tampilan-baca.png)

Yang perlu diketahui:

- Subfolder ikut dibaca dan susunannya dipertahankan di `Hasil` dan di ZIP. Jenis file lain dilewati, begitu juga file dan folder yang namanya diawali titik.
- Semuanya diproses di komputer ini. Halamannya tidak bisa dibuka dari perangkat lain, dan gambar yang tautannya ke internet tidak diambil (tersisa keterangannya).
- Tiap format tujuan disimpan sebagai hasil terpisah. Mengubah file yang sama ke Word tidak menimpa Markdown-nya.
- Gambar menjadi file terpisah hanya untuk Markdown. Di format lain gambar dimasukkan ke dalam dokumennya, dan teks polos tidak memuat gambar.
- Antara Word, PDF, HTML, ODT, EPUB, dan RTF, tampilannya ikut dibawa: jenis dan ukuran huruf, warna, sorotan, perataan, jarak, indentasi, warna dan garis tabel, lebar kolom, serta ukuran halaman. Markdown dan teks polos tidak bisa menyimpan tampilan, jadi hanya isi dan strukturnya yang ikut.
- PDF ke Word menyalin tampilan per halaman, termasuk header, footer, dan nomor halaman. PDF hasil scan tidak punya teks untuk disalin, jadi hanya isinya yang dibaca.
- Header dan footer dari Word ikut ke PDF, ODT, dan RTF. Kotak teks, bentuk gambar, dan naskah berkolom panjang belum ikut. Halaman yang isinya sangat penuh bisa bergeser sedikit, dan rumus di PDF buatan LaTeX terbaca sebagai teks yang susunannya belum rapi.
- Dari PDF, baris yang terpotong disambung lagi menjadi paragraf berdasarkan perkiraan, jadi sesekali bisa keliru. Tabel PDF tanpa garis bisa terbaca sebagai teks biasa.
- Hasil PDF dicetak lewat Microsoft Edge. Kalau Edge tidak ada, pilihan PDF tidak muncul.
- Website memakai `Hasil` dan `index.json` yang sama dengan skrip terminal. Isi `Input Baru` masuk antrean saat server dibuka, dan dipindah ke `Arsip Input` setelah berhasil. File yang ditambahkan lewat halaman tidak diubah atau dipindah.
- Antrean hilang kalau servernya ditutup. Hasil yang sudah selesai tetap ada.
- Kalau ada yang gagal, rinciannya ada di `Web\catatan-masalah.log`.

Kodenya ada di `Web`: `server.py` untuk server, `dokumen.py` untuk konversi antarformat (memakai [Pandoc](https://pandoc.org)), `gaya.py` untuk membawa tampilannya, `tata_pdf.py` untuk PDF ke Word (memakai [pdf2docx](https://github.com/ArtifexSoftware/pdf2docx)), dan `ui\src` untuk tampilan. Setelah mengubah tampilan, jalankan `npm install` sekali lalu `npm run build` di `Web\ui` (perlu Node.js). Tampilan hasil HTML dan PDF diatur di `dokumen.css`, dan gaya hasil Word di `acuan.docx`. Tes: `.venv\Scripts\python -m pytest tests` dari folder `Web`.

## Versi web (tanpa pemasangan)

Tampilannya sama, tetapi seluruh konversi berjalan di browser pengunjung, jadi cukup ditaruh di hosting statis seperti GitHub Pages dan dokumennya tidak dikirim ke mana pun. Bedanya dengan website lokal:

- Kunjungan pertama mengunduh mesin konversi, sekitar 25 sampai 60 MB, tergantung formatnya. Setelah itu disimpan browser.
- Teks di dalam gambar tidak dibaca (tanpa OCR). PDF hasil scan hanya menghasilkan gambar.
- Hasil hilang kalau halamannya ditutup, jadi unduh dulu. File yang sangat besar bisa kehabisan memori.
- Hasil PDF disusun dengan [Typst](https://typst.app), jadi tampilannya sedikit berbeda dari cetakan Edge.
- Perlu Chrome atau Edge 137, Firefox 131, atau Safari 18.4 ke atas.

Kodenya di `Web\publik`. `npm run publik` di `Web\ui` menyusunnya ke `Web\publik\dist`, dan `npm run terbitkan` mengirimnya ke GitHub Pages. Mesinnya [Pyodide](https://pyodide.org), PyMuPDF, dan [Pandoc](https://pandoc.org) versi WebAssembly, dengan versi yang dikunci di `pekerja.js`. Tesnya `tests\test_publik.py` (perlu Playwright).

Bagian selanjutnya menjelaskan skrip terminal. Aturan hasil, OCR, dan keterbatasannya berlaku juga untuk website, kecuali soal subfolder.

## Instalasi skrip terminal (sekali saja)

```
pip install pymupdf4llm nbformat tqdm rapidocr onnxruntime
```

- Gunakan `rapidocr` (versi baru), bukan `rapidocr-onnxruntime`, karena yang lama tidak mendukung Python 3.13.
- Kalau `rapidocr` tidak dipasang, skrip tetap jalan tanpa OCR.
- Root otomatis mengikuti lokasi file `pdf_ipynb_to_md.py`. Semua folder (`Input Baru`, `Hasil`, `Arsip Input`) dan `index.json` dibuat di sebelah skrip, jadi folder ini bisa dipindah atau disalin ke mana saja.

## Cara pakai singkat

1. Taruh file `.pdf` / `.ipynb` langsung di `Input Baru` (atau di subfolder bernama bebas, lihat bagian Pengelompokan).
2. Jalankan:
   ```
   python pdf_ipynb_to_md.py
   ```
3. Pilih mode untuk tiap kelompok saat ditanya.
4. Ambil hasilnya di `Hasil\Hasil x`.

Pertama kali dijalankan, skrip hanya membuat folder `Input Baru` dan menampilkan tutorial. Taruh file lalu jalankan ulang.

## Struktur folder

```
PDF IPYNB to MD\
├── pdf_ipynb_to_md.py
├── README.md
├── index.json          catatan hash, jangan dihapus
├── Buka Website.bat    membuka website lokal
├── Web\                kode website
├── Input Baru\
│   ├── a.pdf           file lepas (jika tidak ada subfolder, hasil langsung di Hasil x)
│   └── Laporan\        subfolder bebas -> kelompok "Laporan"
│       └── b.ipynb
├── Hasil\
│   └── Hasil 1\
│       ├── Chunk 1\
│       │   └── a.md
│       └── Laporan\            (nama mengikuti subfolder input)
│           └── b.md
└── Arsip Input\
    └── 20261112_143005\   satu folder per run (waktu run)
        ├── Chunk 1\
        └── Laporan\        file asli yang sudah diproses
```

## Pengelompokan (chunk)

Satu kelompok adalah kumpulan file yang memakai pengaturan konversi yang sama.

- Tidak ada folder awal di `Input Baru`. Jika tidak ada subfolder, semua file di `Input Baru` dianggap satu kelompok dan hasilnya langsung di `Hasil x\`, tanpa folder kelompok. Arsipnya juga langsung di `Arsip Input\<waktu run>\`.
- Jika ada subfolder, tiap subfolder menjadi satu kelompok dan folder hasilnya memakai nama subfolder itu persis (bukan `Chunk` lagi). Nama bebas, tidak harus `Chunk <angka>`. Urutannya natural (`Materi 2` sebelum `Materi 10`).
- Jika ada subfolder dan masih ada file lepas di `Input Baru`, file lepas itu dikelompokkan sebagai `Chunk 1` agar terpisah dari subfolder lain. Jika ada subfolder bernama `Chunk 1`, nama kelompok file lepas menjadi `Chunk 1 (2)` agar tidak bercampur.
- Subfolder di dalam subfolder tidak dibaca. Subfolder kosong atau yang namanya diawali titik diabaikan.

## Mode konversi

Ditanyakan sekali di awal untuk setiap kelompok. Tekan Enter untuk memilih default (3).

| Mode | Isi hasil |
|------|-----------|
| 1 | Markdown saja |
| 2 | Markdown + gambar terpisah |
| 3 | Markdown + gambar terpisah + teks OCR di bawah gambar (default) |
| 4 | Markdown + teks OCR, gambar tidak disimpan |

Setelah menjawab kelompok pertama, kamu bisa menerapkan mode yang sama ke semua kelompok lain. Untuk melewati semua pertanyaan:

```
python pdf_ipynb_to_md.py --mode 4
```

Catatan mode:
- OCR hanya berlaku untuk PDF. Untuk `.ipynb`, mode 3 sama dengan 2 dan mode 4 sama dengan 1.
- Teks OCR ditulis sebagai blockquote berjudul "Teks OCR:". Hanya teks dengan keyakinan di atas 0,6 dan minimal 20 karakter yang dimasukkan.
- Halaman PDF yang punya teks (minimal 30 karakter) selalu dianggap halaman teks, tidak pernah dijadikan gambar utuh, termasuk scan yang sudah punya lapisan teks. Hanya figur di dalamnya (gambar raster dan grafik vektor besar) yang diambil, dengan margin dan digabung jika berdekatan, lalu diletakkan di akhir teks halaman itu.
- Yang tidak dianggap figur: latar seluas halaman, dekorasi di kop (12% teratas) dan footer (10% terbawah), gambar yang berulang di banyak halaman (logo), tabel, dan kotak teks.
- Halaman tanpa teks tetapi berisi gambar atau grafik (scan murni) dirender utuh pada 200 DPI lalu di-OCR. Halaman kosong tidak menghasilkan file.
- Mode 4 paling hemat jika hasilnya akan dibaca Claude: teks di gambar ikut, tapi tidak ada PNG yang tidak terbaca.

## Hasil

- Semua hasil berada di folder induk `Hasil`. Setiap run yang menghasilkan file baru membuat `Hasil 1`, `Hasil 2`, dan seterusnya, dengan isi dikelompokkan per kelompok (nama subfolder input; tanpa subfolder tidak ada folder kelompok).
- Folder `Hasil n` lama yang masih ada di root otomatis dipindah ke dalam `Hasil`, dan `index.json` ikut diperbarui.
- Kelompok berisi satu file: hasilnya langsung di `Hasil\Hasil x\<kelompok>\`.
- Kelompok berisi lebih dari satu file: tiap file dapat subfolder bernama file lengkap dengan ekstensi, misalnya `laporan.pdf\`.
- Gambar disimpan sebagai `{nama}_img_001.png` dan seterusnya, ditautkan di `.md` dengan path relatif. Format gambar dari `.ipynb` mengikuti sumbernya, sedangkan gambar dari PDF selalu PNG.
- **Hash sama = overwrite (default).** Isi file yang identik dengan yang pernah diproses menimpa hasil lama di folder yang sama, tidak membuat folder baru. Mode terbaru yang berlaku. Nama file di `.md` mengikuti nama file yang terbaru.
- Mau hasil terpisah walau file sudah pernah diproses (misalnya membandingkan hasil setelah skrip diubah)? Jalankan `python pdf_ipynb_to_md.py --baru`. Setiap file dibuatkan folder `Hasil` baru, hasil lama tidak disentuh, dan `index.json` menunjuk ke hasil terbaru.
- File identik dalam satu run hanya diproses sekali.
- Hasil lama baru diganti setelah konversi yang baru selesai. Kalau prosesnya gagal atau dihentikan, hasil lama tetap utuh.
- Gambar yang persis sama di satu PDF disimpan dan di-OCR sekali saja, lalu ditautkan di setiap halaman yang memakainya.
- Kalau catatan di `index.json` menunjuk lokasi lama padahal hasilnya ada di `Hasil n` yang sama, catatannya dibetulkan otomatis. Versi sebelumnya disimpan sebagai `index.cadangan-<waktu>.json`.

## Arsip dan Input Baru

- File yang sukses dipindah ke `Arsip Input\<waktu run>\<nama kelompok>`. Setiap run punya folder arsip sendiri. Jika ada nama file yang sama dalam satu kelompok, diberi akhiran `(2)`, `(3)`, dan seterusnya.
- Setelah run, subfolder yang sudah kosong dihapus. Skrip tidak membuat folder apa pun di `Input Baru`.
- "Input Baru" dianggap kosong jika tidak ada file `.pdf/.ipynb` sama sekali, baik lepas maupun di subfolder.
- File yang gagal diproses tetap berada di tempatnya, lengkap dengan pesan `[GAGAL]` di terminal, sehingga bisa dijalankan ulang.

## Kecepatan

Halaman PDF dibaca oleh beberapa proses sekaligus, paling banyak 6 (`MAX_WORKERS`). Jumlahnya mengikuti panjang PDF, inti CPU, dan RAM yang masih bebas. OCR berjalan satu gambar per waktu dan biasanya menjadi bagian terlama; matikan kalau teks di dalam gambar tidak diperlukan.

## Halaman PDF yang macet atau teksnya hilang

Tiap halaman PDF diproses dengan batas waktu 60 detik (`PAGE_TIMEOUT` di skrip). Hasil tiap halaman juga diperiksa kelengkapannya: jumlah kata di Markdown dibandingkan dengan kata yang ada di halaman asli. Jika kurang dari 85% (`TEXT_MIN_RATIO`), misalnya karena kop atau garis dekorasi membuat teks dianggap bagian gambar, halaman dicoba ulang dengan mode lain (tanpa deteksi grafik, lalu tanpa tabel), dan terakhir diambil sebagai teks polos. Halaman yang macet mengikuti urutan yang sama. Pesan `[LAMBAT]` (macet atau error) dan `[TEKS]` (teks tidak lengkap) menampilkan nomor halamannya.

## Progress bar

Dua bar tampil di terminal: **Total** untuk jumlah file yang sudah selesai, dan **Dokumen** untuk file yang sedang berjalan (satuannya halaman untuk PDF dan sel untuk notebook). Pesan status tampil di atasnya:

| Pesan | Arti |
|-------|------|
| `[BARU]` | Hasil dibuat di folder `Hasil` baru |
| `[OVERWRITE]` | Hash sama, hasil lama ditimpa |
| `[SKIP]` | Isinya sama dengan file lain di run yang sama |
| `[TUNDA]` | Duplikat dari file yang gagal, tetap di Input Baru |
| `[GAGAL]` | Konversi gagal, file tetap di tempatnya |
| `[LAMBAT]` | Halaman PDF macet atau error, dicoba mode lain atau teks polos |
| `[TEKS]` | Teks halaman PDF tidak lengkap di hasil, dicoba mode lain atau teks polos |

## Keterbatasan

- Gambar dari PDF diambil dengan merender area figur pada 150 DPI (halaman gambar utuh 200 DPI), bukan mengambil file aslinya. Gambar sangat kecil (di bawah 3% ukuran halaman) bisa terlewat. Deteksi halaman gambar vs teks memakai heuristik; kalau masih meleset, ubah konstanta `PAGE_TEXT_MIN`, `MARGIN_TOP`, `MARGIN_BOTTOM`, `REPEAT_FRAC`, `VEC_MIN_AREA`, `VEC_MAX_WORDS` di bagian atas skrip.
- OCR kurang akurat untuk rumus, tabel dalam gambar, dan tulisan tangan. Teks OCR dari grafik tidak menggantikan datanya.
- OCR menambah waktu proses, sekitar 1–3 detik per gambar di CPU.
- Struktur tabel dan heading mengikuti mode klasik pymupdf4llm, jadi hasilnya bisa perlu dicek untuk PDF dengan tata letak rumit. Halaman yang jatuh ke teks polos kehilangan struktur tabel dan heading, tapi teksnya lengkap.

## Pemecahan masalah

- **`ModuleNotFoundError`**: jalankan ulang perintah `pip install` di atas, dengan Python yang sama dengan yang menjalankan skrip (misalnya `py -3.13 -m pip install ...`).
- **Pesan "rapidocr belum terpasang"**: OCR dinonaktifkan otomatis. Pasang `rapidocr` dan `onnxruntime` untuk mengaktifkannya.
- **"Input Baru kosong"**: taruh file langsung di `Input Baru` atau di subfolder di dalamnya, lalu jalankan ulang.
- **Mau mengulang file yang sudah diarsip**: pindahkan kembali ke `Input Baru` (atau subfolder di dalamnya). Hasil lamanya akan ditimpa karena hash-nya sama.
