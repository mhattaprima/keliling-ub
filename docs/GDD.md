# Game Design Document (GDD) — Keliling UB

> **Status Dokumen:** Tahap 1 — Menunggu ACC Pengguna  
> **Lokasi Peta:** Kampus I Universitas Brawijaya, Jl. Veteran, Malang, Jawa Timur  
> **Stack:** Blender 5.3 (3D Modeling & Export `.glb`) → Three.js (Static Web Game, Vite)

---

## 1. Konsep & Identitas Game

**Keliling UB** adalah game eksplorasi kampus 3D interaktif berbasis **website statis** (tanpa backend). Pemain berperan sebagai **mahasiswa Universitas Brawijaya berjas almamater biru dongker** yang bebas mengelilingi seluruh Kampus I UB dengan skala nyata **1:1 meter**, menggunakan empat pilihan moda transportasi: **Jalan Kaki**, **Sepeda**, **BEAM UB (Beam Rover)**, dan **Motor**.

### Tujuan Pengalaman
- Menghadirkan tata letak jalan, ukuran gedung, orientasi mata angin, dan jarak tempuh yang **akurat sesuai dunia nyata** (berbasis data OpenStreetMap resmi Kampus I UB).
- Visual bersih, realistis, dan nyaman dilihat (**Architectural Clean & Realistic PBR**) dengan performa halus di desktop (**60 FPS**) maupun mobile (**30+ FPS**).
- Cocok untuk calon mahasiswa, mahasiswa baru (Maba), alumni yang ingin nostalgia, maupun pengunjung umum.

---

## 2. Akurasi Peta, Data OSM & Sistem Koordinat

Seluruh footprint gedung, jaringan jalan, trotoar, taman, dan posisi gerbang diambil langsung dari **OpenStreetMap API 0.6** (`data/ub-osm-raw.json`, 2.2 MB) lalu diproses menjadi katalog landmark (`data/ub-landmarks.json`).

### Ringkasan Data Nyata Kampus I UB
| Metrik | Jumlah / Nilai |
|---|---|
| Area Bounding Box | `lat -7.9578 s/d -7.9482`, `lon 112.6085 s/d 112.6198` |
| Ukuran Area Nyata | **1.245,8 m × 1.061,5 m** (~1,32 km²) |
| Total Titik Geografis (Nodes) | **8.859** |
| Total Bangunan Nyata (Poligon) | **1.136** (1.128 way + 8 relation; **205** bernama) |
| Total Ruas Jalan & Jalur | **590** (service 244, residential 122, living_street 89, footway 85, primary 29, path 10, secondary 3, primary_link 3, steps 3, pedestrian 1, cycleway 1) |
| Ruang Terbuka Hijau / Taman | **21** area |
| Elemen Air / Saluran | **9** ruas |
| Landmark Katalog Terverifikasi OSM | **30 / 30 cocok 100%** |

### Konvensi Koordinat Lokal (`1 unit = 1 meter`)
- **Titik Pusat Origin `(0, 0, 0)`:** Lapangan Rektorat / Bundaran UB (`lat = -7.9525, lon = 112.6138`).
- **Blender (`+Z` atas):** `x = +Timur (m)`, `y = +Utara (m)`, `z = +Atas (m)`.
- **Three.js (`+Y` atas):** `localX = +Timur (m)`, `localY = +Atas (m)`, `localZ = +Selatan (m)` (`localZ = -blenderY`).

---

## 3. Daftar Landmark & Fakultas Kampus I UB (30 Titik Terverifikasi)

Tier detail untuk pemodelan Blender (Tahap 2):
- **Hero:** Fasad arsitektur khas, atap/kubah/menara, kanopi, kaca jendela, papan nama, detail pelataran.
- **Detailed:** Proporsi gedung nyata, warna fasad & lantai sesuai fakultas, kisi jendela & atap akurat, papan nama lokasi.
- **Context:** Seluruh ~1.100 bangunan sekitar (di dalam & tepi kampus seperti Jl. Veteran, Watugong, MT Haryono, Bethek) agar cakrawala terasa penuh dan realistis.

| # | Nama Landmark | Singkatan | Kategori | Tier | Koordinat Lokal Three.js (`X`, `Z` m) | Referensi OSM |
|---:|---|---|---|---|---:|---|
| 1 | Gapura Utama Universitas Brawijaya | Gapura UB | Gerbang | **Hero** | `-51.33, 369.30` | `way/1189283906` |
| 2 | Bundaran Tugu UB | Bundaran | Landmark | **Hero** | `70.55, 12.21` | `way/226021667` |
| 3 | Gedung Rektorat Universitas Brawijaya | Rektorat | Landmark | **Hero** | `-81.53, -20.02` | `relation/21205466` |
| 4 | Gedung Rektorat Lama | Rektorat Lama | Landmark | **Hero** | `-125.89, -25.58` | `relation/16086993` |
| 5 | Lapangan Rektorat UB | Lap. Rektorat | Landmark | **Hero** | `28.16, 6.09` | `way/395819947` |
| 6 | Gedung Widyaloka | Widyaloka | Landmark | **Hero** | `-24.90, -82.50` | `way/395819952` |
| 7 | Perpustakaan Pusat Brawijaya | Perpus Pusat | Fasilitas | **Hero** | `-9.50, 81.18` | `relation/17960607` |
| 8 | Masjid Raden Patah (MRP) | MRP | Ibadah | **Hero** | `189.27, -91.38` | `way/395819948` |
| 9 | Gedung Samantha Krida (Samkri) | Samkri | Fasilitas | **Hero** | `250.59, 48.29` | `way/395819942` |
| 10 | GOR Pertamina UB | GOR Pertamina | Olahraga | **Hero** | `291.42, 110.95` | `way/395819941` |
| 11 | Fakultas Ilmu Komputer (FILKOM) | FILKOM | Fakultas | **Hero** | `80.83, 165.93` | `way/249845784` |
| 12 | Gedung UKM / Student Center | UKM / SC | Fasilitas | Detailed | `263.59, -50.48` | `way/403233860` |
| 13 | Fakultas Kedokteran (FK) | FK | Fakultas | Detailed | `-66.28, 150.79` | `way/395819936` |
| 14 | Fakultas Kedokteran Gigi (FKG) & RSGM | FKG | Fakultas | Detailed | `57.91, 356.48` | `way/395819955` |
| 15 | Fakultas Hukum (FH) | FH | Fakultas | Detailed | `-31.88, -148.93` | `way/395819934` |
| 16 | Fakultas Ekonomi dan Bisnis (FEB) | FEB | Fakultas | Detailed | `31.06, -74.01` | `way/438095296` |
| 17 | Fakultas Ilmu Administrasi (FIA) | FIA | Fakultas | Detailed | `92.92, -304.79` | `way/395824768` |
| 18 | Fakultas Ilmu Sosial & Ilmu Politik (FISIP) | FISIP | Fakultas | Detailed | `-220.00, -220.77` | `way/395862492` |
| 19 | Fakultas Ilmu Budaya (FIB) | FIB | Fakultas | Detailed | `-133.03, -87.45` | `way/395862507` |
| 20 | Fakultas MIPA (FSTeM) | FMIPA | Fakultas | Detailed | `-221.85, -142.23` | `way/395862503` |
| 21 | Fakultas Teknik (FT) | FT | Fakultas | Detailed | `0.44, -395.72` | `way/395824776` |
| 22 | Fakultas Pertanian (FP / FBiPK) | FP | Fakultas | Detailed | `-181.57, 153.89` | `way/395824780` |
| 23 | Fakultas Peternakan (Fapet / FTAB) | Fapet | Fakultas | Detailed | `148.86, -7.80` | `way/395819960` |
| 24 | Fakultas Perikanan & Ilmu Kelautan (FPIK) | FPIK | Fakultas | Detailed | `-253.38, 76.93` | `way/1047363317` |
| 25 | Fakultas Teknologi Pertanian (FTP / FAST) | FTP | Fakultas | Detailed | `-291.62, -79.02` | `way/395862494` |
| 26 | Fakultas Vokasi UB | Vokasi | Fakultas | Detailed | `256.55, 320.36` | `way/561397426` |
| 27 | Gerbang Watugong | Gerbang Watugong | Gerbang | Detailed | `-231.23, -392.51` | `way/1189283911` |
| 28 | Gerbang Soekarno-Hatta (Suhat) | Gerbang Suhat | Gerbang | Detailed | `139.42, -229.28` | `way/1189283908` |
| 29 | Gerbang BNI Veteran | Gerbang BNI | Gerbang | Detailed | `183.57, 296.83` | `way/1189283907` |
| 30 | Gerbang Bethek (Jl. Mayjen Panjaitan) | Gerbang Bethek | Gerbang | Detailed | `309.84, -106.41` | `way/1189283909` |

> **Catatan FKH:** Fakultas Kedokteran Hewan (FKH) UB secara fisik berlokasi di **Kampus II Puncak Dieng**, terpisah dari Kampus I Jl. Veteran Malang. Cakupan peta ini berfokus penuh pada Kampus I Veteran sesuai batas nyata dunia asli.  
> **Catatan Penamaan OSM:** Beberapa gedung fakultas di data OSM terbaru telah menggunakan nama baru (`FSTeM` untuk MIPA, `FBiPK` untuk Pertanian, `FAST` untuk FTP, `FTAB` untuk Peternakan) sehingga di game tetap ditampilkan berdampingan dengan singkatan populernya agar akrab bagi semua generasi mahasiswa UB.

---

## 4. Arahan Visual — Architectural Clean & Realistic (PBR)

- **Palet Warna & Material Khas UB:**
  - **Bata Merah Terakota** — Gapura Utama Jl. Veteran & ornamen pagar keliling UB.
  - **Plester Putih Bersih / Krem Hangat / Abu Arsitektural** — dinding gedung fakultas dan Rektorat.
  - **Biru Dongker & Emas UB** — aksen fasad, papan nama gedung, bendera, dan jas almamater mahasiswa.
  - **Kaca Jendela Reflektif** — roughness rendah untuk pantulan langit & matahari yang hidup.
  - **Atap Genteng Terakota, Metal Biru/Abu, & Dak Beton** — dibedakan sesuai jenis bangunan aslinya.
  - **Aspal Jalan & Paving Trotoar** — dengan garis marka jalan, zebra cross, dan kanstin trotoar.
- **Lingkungan & Properti Kampus (Instanced):** Pohon peneduh jalan (angsana/mahoni), pohon palem di poros Rektorat, lampu jalan kampus, bangku taman, tiang bendera Lapangan Rektorat, dan pagar keliling.
- **Preset Pencahayaan (3 Waktu):**
  1. **Pagi** — cahaya sejuk cerah, bayangan lembut miring dari timur.
  2. **Siang** — matahari tinggi, langit biru cerah khas Malang yang sejuk.
  3. **Sore (Golden Hour)** — cahaya keemasan hangat, bayangan panjang dramatis.

---

## 5. Karakter Mahasiswa UB & Sistem Transportasi (Third-Person)

### Karakter Utama
- Model 3D mahasiswa UB proporsional (tinggi ~1,7 m):
  - **Jas Almamater UB berwarna biru dongker (`#0F2B5B`)** lengkap dengan **emblem logo UB** di dada kiri.
  - Kemeja putih, celana panjang gelap, tas ransel ringan, dan sepatu kasual.
  - Saat berkendara **BEAM UB**, otomatis mengenakan **helm ungu khas Beam**; saat berkendara **Motor**, mengenakan **helm hitam**.
- Animasi dasar (rigged / procedural skeletal motion): `idle`, `walk`, `run`, `bike-ride` (mengayuh pedal), `beam-ride` (duduk tegak di Beam Rover + kaki di dek/pedal), `motor-ride` (posisi berkendara + tangan di setang).

### 4 Mode Transportasi
Pemain dapat berpindah moda secara instan melalui tombol keyboard **`1` / `2` / `3` / `4`** atau tombol ikon di HUD:

| Mode | Tombol | Kecepatan Jelajah | Kecepatan Sprint / Boost | Karakteristik |
|---|---|---:|---:|---|
| **Jalan Kaki** | `1` | ~1,8 m/s (6,5 km/jam) | ~4,5 m/s (16 km/jam) | Bebas masuk plaza, Lapangan Rektorat, trotoar, dan sela gedung. |
| **Sepeda** | `2` | ~5,5 m/s (20 km/jam) | ~8,5 m/s (30 km/jam) | Belok lincah, animasi kayuhan kaki & roda berputar. |
| **BEAM UB (Beam Rover)** | `3` | ~6,9 m/s (**25 km/jam**) | ~6,9 m/s (maks resmi UB) | Sepeda/skuter listrik duduk resmi UB berwarna **ungu (`#6E2CF4`) & hitam matte**, **keranjang depan**, dek pijakan + pedal, roda besar 26", modul IoT di setang, **helm ungu otomatis**, standar ganda, serta titik **Beam Drop Zone / Shelter** tersebar di kampus. |
| **Motor** | `4` | ~14,0 m/s (50 km/jam) | ~18,0 m/s (65 km/jam) | Motor harian mahasiswa, akselerasi & pengereman halus, lean ringan saat belok, lampu depan, helm hitam otomatis. |

### Sistem Kamera
- **Third-Person Follow + Orbit:** Mengikuti karakter dari belakang dengan redaman halus (*smooth damping*), sudut pandang dapat diputar bebas dengan mouse/touch, zoom scroll, serta **anti-clipping raycast** agar kamera tidak menembus tembok gedung.
- **Mode Drone / Aerial View (`C`):** Kamera bebas melayang di atas kampus untuk melihat keseluruhan tata letak UB dari udara.

---

## 6. Fitur Eksplorasi & Antarmuka (UI/UX)

1. **Minimap 2D Interaktif:** Menampilkan denah jalan kampus, posisi & arah pandang pemain secara real-time, serta pin seluruh 30 landmark.
2. **Menu Fast Travel:** Daftar landmark berdasarkan kategori (Gerbang, Landmark Utama, Fakultas, Fasilitas, Ibadah & Olahraga) untuk teleport langsung ke depan lokasi.
3. **Discovery Tracker (`X / 30`):** Saat pemain mendekati radius landmark, muncul toast/kartu informasi singkat mengenai tempat tersebut dan progres tersimpan otomatis di `localStorage`.
4. **Kontrol Desktop & Mobile:**
   - Desktop: `WASD` / panah gerak, `Shift` sprint/boost, `Space` rem/lompat ringan, Mouse drag/Pointer Lock putar kamera, `1/2/3/4` ganti moda, `C` mode drone, `M` buka peta besar.
   - Mobile: Joystick virtual kiri, swipe kanan putar kamera, tombol cepat moda transportasi & peta.
5. **Loading Screen & HUD Minimalis:** Progress bar pemuatan `.glb`, penunjuk nama area saat ini, speedometer kecil saat naik sepeda/motor, dan tombol ganti waktu (Pagi / Siang / Sore).

---

## 7. Arsitektur Aset Blender → Three.js (Rencana Tahap 2 & 3)

### Pipeline Modular `.glb` (`blender/exports/`)
| File Aset | Isi |
|---|---|
| `ub-terrain-roads.glb` | Tanah dasar, jaringan jalan aspal, Bundaran UB, trotoar, Lapangan Rektorat, taman & saluran air |
| `ub-hero-landmarks.glb` | 11 landmark Hero (Gapura Veteran, Bundaran, Rektorat, Rektorat Lama, Lap. Rektorat, Widyaloka, Perpus Pusat, MRP, Samkri, GOR Pertamina, FILKOM) |
| `ub-buildings.glb` | Gedung fakultas (Detailed) & ~1.100 bangunan konteks dari footprint OSM |
| `ub-props.glb` | Mesh prototipe untuk `InstancedMesh` di Three.js (pohon angsana, palem, lampu jalan, bangku, **Beam Shelter / Drop Zone**, papan petunjuk UB) |
| `ub-colliders.glb` | Mesh tabrakan ringan tidak terlihat untuk gedung & batas pagar kampus |
| `ub-student.glb` | Karakter mahasiswa UB berjas almamater biru dongker + varian helm ungu (BEAM) & helm hitam (Motor) |
| `ub-bicycle.glb` | Sepeda kampus |
| `ub-beam-rover.glb` | Armada **BEAM UB (Beam Rover)** ungu-hitam dengan keranjang depan, pedal, modul IoT, dan roda 26" |
| `ub-motorcycle.glb` | Motor harian mahasiswa |

### Target Teknis & Performa
- **Total Ukuran Aset `.glb` Terkompresi:** `< 25 MB` (Draco/Meshopt + tekstur PBR teroptimasi).
- **Performa:** Stabil **60 FPS** di desktop/laptop modern, **30+ FPS** di smartphone.
- **Deployment:** **100% website statis** (`web/dist/`), siap di-host gratis di GitHub Pages, Netlify, atau Vercel tanpa server backend.
