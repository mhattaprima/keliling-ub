# Keliling UB

Game eksplorasi kampus 3D interaktif **Kampus I Universitas Brawijaya, Jl. Veteran, Malang** berbasis **website statis** (Three.js + Blender 5.3, tanpa backend).

**Live Demo:** [https://mhattaprima.github.io/keliling-ub/](https://mhattaprima.github.io/keliling-ub/)

Jelajahi seluruh Kampus I UB dalam skala nyata **1:1 meter** menggunakan karakter **mahasiswa UB berjas almamater biru dongker** dengan 4 moda transportasi: **Jalan Kaki**, **Sepeda**, **BEAM UB (`Beam Rover`)**, dan **Motor**.

---

## Fitur Utama

- **Peta Nyata 1:1 Meter (OpenStreetMap API 0.6):**
  - 1.136 poligon bangunan (143 fakultas & fasilitas detail + 968 bangunan konteks + 25 struktur hero), 590 ruas jalan & trotoar, 21 area hijau, dan 9 saluran air.
  - 30 landmark & gerbang utama terverifikasi OSM (Gapura Utama Veteran, Bundaran Tugu UB dengan Menara Jam & tulisan melengkung, Gedung Rektorat 54,6 m beratap Joglo 3 tingkat, Widyaloka, Perpustakaan Pusat, Masjid Raden Patah, Samantha Krida, GOR Pertamina, FILKOM F 12 lantai, FEB Gedung Utama, FIA, FH, FISIP, FIB, FMIPA, FT, FP, Fapet, FPIK, FTP, Vokasi, serta 4 gerbang sekunder).
- **4 Moda Transportasi Mahasiswa UB:**
  - **`1` Jalan Kaki:** Jalan, lari (`Shift`), dan lompat ringan (`Space`).
  - **`2` Sepeda:** Sepeda kampus dengan animasi kayuhan pedal & roda.
  - **`3` BEAM UB (`Beam Rover`):** Armada sepeda/skuter listrik resmi UB warna **ungu-hitam** lengkap dengan keranjang depan, modul IoT, **helm ungu otomatis**, dan batas kecepatan resmi **25 km/jam**.
  - **`4` Motor:** Motor harian mahasiswa dengan **helm hitam otomatis**, rem (`Space`), dan lean saat berbelok (hingga 65 km/jam).
- **Kamera & Pencahayaan:**
  - Third-person smooth follow + orbit mouse/sentuh + anti-clipping + zoom scroll.
  - **Mode Drone / Aerial (`C`)** untuk melihat seluruh kampus & pegunungan Malang dari udara.
  - Toggle waktu **Pagi / Siang / Sore Golden Hour (`T`)** dengan **precomputed Rayleigh + Mie atmospheric scattering** (HDR `HalfFloat`), **ACESFilmic tone mapping**, subtle bloom, bayangan real-time, serta tekstur **PBR prosedural** yang dibuat langsung lewat kode (tanpa gambar eksternal).
- **Eksplorasi & UI:**
  - **Minimap 2D interaktif** berbasis jalan asli OSM.
  - **Fast Travel (`M`)** ke seluruh 30 lokasi dengan pencarian & filter kategori, plus **Discovery Tracker (`X / 30`)** tersimpan di `localStorage`.
  - Efek suara opsional berbasis Web Audio (lonceng/klakson `B`).
  - Responsif desktop & mobile (joystick virtual layar sentuh).

---

## Kontrol

| Aksi | Desktop | Mobile |
|---|---|---|
| Bergerak / belok | `W A S D` atau tombol panah | Joystick virtual kiri |
| Lari / akselerasi cepat | `Shift` | Dorong joystick penuh |
| Lompat / rem kendaraan | `Space` | - |
| Putar kamera | Seret mouse | Geser layar |
| Zoom kamera | Scroll mouse | - |
| Ganti moda | `1` Jalan, `2` Sepeda, `3` BEAM, `4` Motor | Tombol dok bawah |
| Lonceng / klakson | `B` | Tombol `Bel` |
| Kamera Drone / 3rd Person | `C` (`E`/`Q` naik-turun di Drone) | Tombol kamera atas |
| Ganti waktu (Pagi/Siang/Sore) | `T` | Tombol `Waktu` |
| Peta & Fast Travel | `M` | Klik minimap / `Peta` |
| Panduan kontrol | `H` | Tombol `Bantuan` |

---

## Menjalankan Lokal

Pastikan Node.js 20+ sudah terpasang:

```bash
cd web
npm install
npm run dev
```

Build produksi statis (output di `web/dist/`):

```bash
cd web
npm run build
npm run preview
```

Script `predev` / `prebuild` (`web/scripts/sync-models.mjs`) otomatis menyalin seluruh `.glb` dari `blender/exports/` dan decoder Draco lokal dari `node_modules/three` ke `web/public/`.

---

## Deploy Statis (Gratis)

- **GitHub Pages (Live):** [https://mhattaprima.github.io/keliling-ub/](https://mhattaprima.github.io/keliling-ub/) — dideploy otomatis via workflow [.github/workflows/deploy-pages.yml](.github/workflows/deploy-pages.yml) pada setiap push ke `main`.
- **Netlify / Vercel:** Atur **Root Directory** ke `web`, **Build Command** `npm run build`, dan **Output Directory** `dist`.

---

## Struktur Repository

- `data/` — Script pengambilan OpenStreetMap & katalog 30 landmark Kampus I UB (`ub-osm-raw.json`, `ub-landmarks.json`).
- `docs/GDD.md` — Game Design Document.
- `blender/` — Script generator Blender 5.3 (`scripts/`), tekstur logo (`textures/`), file master (`keliling-ub.blend`), render preview (`renders/`), dan 9 aset `.glb` teroptimasi (`exports/`, total ~7,5 MB).
- `web/` — Aplikasi web statis Vite + TypeScript + Three.js (`src/`, `public/data/`, `public/draco/`).

---

*Data geografis © kontributor OpenStreetMap.*
