'use strict';
// Versi publik: pengganti server.py. Antrean dan hasil hanya hidup di tab ini.
// web.js memanggil mesinPeramban.minta() dengan alamat yang sama seperti ke server lokal.
(() => {
  const MASUK = ['pdf', 'ipynb', 'docx', 'odt', 'epub', 'rtf', 'html', 'md', 'txt'], KELUAR = ['md', 'docx', 'pdf', 'html', 'txt', 'odt', 'epub', 'rtf'];
  const items = [], hasil = new Map(), url = new Map();
  let nomor = 0, jalan = false, berhenti = false, siapkan = '', pekerja, selesaikan, belumDiunduh = false;

  const json = (d, status = 200) => new Response(JSON.stringify(d), { status, headers: { 'Content-Type': 'application/json' } });
  const salah = (pesan) => json({ pesan }, 400);
  const aman = (n) => n.replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').replace(/^\.+|[. ]+$/g, '') || '_';
  const keadaan = () => ({ jalan, berhenti: berhenti && jalan, siapkan, masuk: MASUK, keluar: KELUAR, basis: '', items: items.map(({ file, ...i }) => ({ ...i })) });

  function mulaiPekerja() {
    if (pekerja) return pekerja;
    pekerja = new Worker('pekerja.js', { type: 'module' });
    pekerja.onmessage = ({ data: d }) => {
      if (d.jenis === 'siapkan') { siapkan = d.teks; return; }
      const i = items.find((x) => x.id === d.id);
      if (d.jenis === 'maju') { if (i) Object.assign(i, { selesai: d.selesai, total: d.total }); return; }
      selesaikan?.(d);
    };
    pekerja.onerror = () => { pekerja?.terminate(); pekerja = null; siapkan = ''; selesaikan?.({ jenis: 'gagal', pesan: 'Mesin konversinya tidak bisa dijalankan. Perbarui browser, atau muat ulang halaman ini.' }); };
    return pekerja;
  }

  async function sidik(data, ke) {
    const b = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
    return `${[...b].map((x) => x.toString(16).padStart(2, '0')).join('')}_${ke}`;
  }

  async function kerjakan(gambar, ke) {
    const tidur = await navigator.wakeLock?.request('screen').catch(() => null), sudah = new Map();
    for (let i; !berhenti && (i = items.find((x) => x.status === 'menunggu'));) {
      Object.assign(i, { status: 'jalan', selesai: 0, total: 0, pesan: '', periksa: [] });
      try {
        const data = await i.file.arrayBuffer(), h = await sidik(data, ke), nama = aman(i.nama), jalur = i.folder ? `${i.folder}/${i.nama}` : i.nama;
        if (sudah.has(h)) { Object.assign(i, { status: 'sama', hash: h, pesan: `Isinya sama dengan ${sudah.get(h)}.` }); continue; }
        const d = await new Promise((ya) => { selesaikan = ya; mulaiPekerja().postMessage({ jenis: 'ubah', id: i.id, nama, ke, gambar, data }, [data]); });
        if (d.jenis === 'berhenti') { Object.assign(i, { status: 'menunggu', selesai: 0, total: 0 }); break; }
        if (d.jenis === 'gagal') throw new Error(d.pesan);
        for (const [k, u] of url) if (k.startsWith(`${h}/`)) { URL.revokeObjectURL(u); url.delete(k); }
        hasil.set(h, { nama: i.nama, files: d.files, teks: d.teks, format: ke, waktu: new Date().toISOString() });
        sudah.set(h, jalur); belumDiunduh = true;
        Object.assign(i, { status: 'selesai', hash: h, periksa: d.periksa, selesai: i.total });
      } catch (e) {
        Object.assign(i, { status: 'gagal', pesan: e.name === 'NotReadableError' || e.name === 'NotFoundError' ? 'File tidak bisa dibaca lagi. Tambahkan ulang, lalu coba lagi.' : e.message });
      }
    }
    selesaikan = null; jalan = false; berhenti = false;
    tidur?.release().catch(() => {});
  }

  // ---- ZIP tanpa kompresi: isinya umumnya sudah terkompresi ----
  const TABEL = Uint32Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xEDB88320 ^ (n >>> 1) : n >>> 1; return n; });
  const crc = (b) => { let c = ~0; for (let i = 0; i < b.length; i++) c = TABEL[(c ^ b[i]) & 255] ^ (c >>> 8); return ~c >>> 0; };
  function zip(isi) {
    const bagian = [], pusat = [], t = new Date();
    const jam = t.getHours() << 11 | t.getMinutes() << 5 | t.getSeconds() >> 1, tgl = t.getFullYear() - 1980 << 9 | t.getMonth() + 1 << 5 | t.getDate();
    const kepala = (panjang, ...isi) => { const d = new DataView(new ArrayBuffer(panjang)); let p = 0; for (const [n, v] of isi) { if (n === 4) d.setUint32(p, v, true); else d.setUint16(p, v, true); p += n; } return new Uint8Array(d.buffer); };
    let letak = 0, besarPusat = 0;
    for (const [nama, data] of isi) {
      const n = new TextEncoder().encode(nama), c = crc(data), sama = [[2, 20], [2, 0x800], [2, 0], [2, jam], [2, tgl], [4, c], [4, data.length], [4, data.length], [2, n.length], [2, 0]];
      bagian.push(kepala(30, [4, 0x04034b50], ...sama), n, data);
      pusat.push(kepala(46, [4, 0x02014b50], [2, 20], ...sama, [2, 0], [2, 0], [2, 0], [4, 0], [4, letak]), n);
      letak += 30 + n.length + data.length; besarPusat += 46 + n.length;
    }
    const banyak = isi.length;
    return new Blob([...bagian, ...pusat, kepala(22, [4, 0x06054b50], [2, 0], [2, 0], [2, banyak], [2, banyak], [4, besarPusat], [4, letak], [2, 0])]);
  }

  function unduhan({ ids = [], hashes = [] }) {
    const pilihan = [...items.filter((i) => ids.includes(i.id) && hasil.has(i.hash)).map((i) => [i.hash, i.folder, i.nama]), ...hashes.filter((h) => hasil.has(h)).map((h) => [h, '', hasil.get(h).nama])];
    if (!pilihan.length) return salah('Tidak ada hasil yang bisa diunduh.');
    const kirim = (blob, nama) => { if (pilihan.length >= hasil.size) belumDiunduh = false; return new Response(blob, { headers: { 'Content-Disposition': `attachment; filename*=UTF-8''${encodeURIComponent(nama)}` } }); };
    if (pilihan.length === 1) {
      const { files, nama } = hasil.get(pilihan[0][0]);
      return files.length === 1 ? kirim(new Blob([files[0][1]]), files[0][0]) : kirim(zip(files), `${nama.replace(/\.[^.]+$/, '')}.zip`);
    }
    const dipakai = new Set(), isi = [];
    for (const [h, folder, nama] of pilihan) {
      const induk = folder ? `${folder.split('/').map(aman).join('/')}/` : '', titik = nama.lastIndexOf('.');
      let j = aman(nama);
      for (let k = 2; dipakai.has((induk + j).toLowerCase()); k++) j = aman(`${nama.slice(0, titik)} (${k})${nama.slice(titik)}`);
      dipakai.add((induk + j).toLowerCase());
      for (const [n, b] of hasil.get(h).files) isi.push([`${induk}${j}/${n}`, b]);
    }
    const akar = new Set(pilihan.map(([, f, n]) => f ? f.split('/')[0] : n));
    return kirim(zip(isi), `${akar.size === 1 && pilihan[0][1] ? aman([...akar][0]) : `Dokumen ${new Date().toISOString().slice(0, 10)}`}.zip`);
  }

  async function minta(alamat, { body } = {}) {
    const u = new URL(alamat, location.href), jalur = u.pathname.replace(/^.*(?=\/api\/)/, '');
    if (jalur === '/api/unggah') {
      const bagian = u.searchParams.get('jalur').split('/').filter(Boolean), nama = bagian.pop();
      if (!body.size) return salah('File kosong.');
      const akhiran = nama.split('.').pop().toLowerCase();
      items.push({ id: ++nomor, nama, folder: bagian.join('/'), file: body, ukuran: body.size, status: 'menunggu', selesai: 0, total: 0, satuan: { pdf: 'halaman', ipynb: 'sel' }[akhiran] || 'bagian', pesan: '', hash: '', periksa: [] });
      if (nomor === 1) mulaiPekerja().postMessage({ jenis: 'siap' });      // mesinnya disiapkan selagi pengguna memilih format
      return json({ id: nomor });
    }
    const d = typeof body === 'string' ? JSON.parse(body) : {};
    if (jalur === '/api/riwayat') return json([...hasil].map(([hash, r]) => ({ hash, nama: r.nama, folder: '', format: r.format, gambar: r.files.length - 1, waktu: r.waktu, ada: true })).sort((a, b) => b.waktu.localeCompare(a.waktu)));
    const h = /^\/api\/(hasil|teks)\/(\w+)$/.exec(jalur);
    if (h) {
      const r = hasil.get(h[2]);
      if (!r) return salah('Hasil ini sudah tidak ada. Hasil hilang kalau halaman ditutup.');
      return h[1] === 'teks' ? new Response(r.teks) : json({ teks: r.teks.slice(0, 150000), terpotong: r.teks.length > 150000 });
    }
    if (jalur === '/api/unduh') return unduhan(d);
    if (jalur === '/api/mulai') {
      for (const i of items) if (d.ulangi?.includes(i.id) && i.status === 'gagal') Object.assign(i, { status: 'menunggu', pesan: '', selesai: 0, total: 0 });
      if (!jalan && items.some((i) => i.status === 'menunggu')) { jalan = true; berhenti = false; kerjakan(d.gambar, d.ke); }
    } else if (jalur === '/api/berhenti') {
      berhenti = true; siapkan = '';
      pekerja?.terminate(); pekerja = null;                       // disiapkan lagi dari simpanan browser saat dibutuhkan
      selesaikan?.({ jenis: 'berhenti' });
    } else if (jalur === '/api/hapus') {
      for (let n = items.length - 1; n >= 0; n--) if (d.ids.includes(items[n].id) && items[n].status !== 'jalan') items.splice(n, 1);
    }
    return json(keadaan());
  }

  function gambar(hash, nama) {
    const k = `${hash}/${nama}`, f = hasil.get(hash)?.files.find(([n]) => n === nama);
    if (!f) return 'data:,';
    if (!url.has(k)) url.set(k, URL.createObjectURL(new Blob([f[1]], { type: { svg: 'image/svg+xml', jpg: 'image/jpeg' }[nama.split('.').pop()] || `image/${nama.split('.').pop()}` })));
    return url.get(k);
  }

  addEventListener('beforeunload', (e) => { if (jalan || belumDiunduh) e.preventDefault(); });
  window.mesinPeramban = { minta, gambar };
})();
