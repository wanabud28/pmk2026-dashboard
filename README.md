# Dashboard Prediksi Musim Kemarau 2026 — Indonesia

Dashboard interaktif berskala nasional untuk **Prediksi Musim Kemarau 2026** di Indonesia. Mengintegrasikan **699 Zona Musim (ZOM)** dari BMKG menjadi tampilan per **kabupaten/kota** (473/514 kab/kota tercakup), lengkap dengan peta choropleth, statistik nasional, dan tabel detail.

🌐 **Demo:** `https://wanabud28.github.io/pmk2026-dashboard/` (aktif setelah GitHub Pages di-enable)

📄 **Sumber data:** [Buku PMK 2026 BMKG](https://www.bmkg.go.id) — Tabel Prediksi Musim Kemarau 2026 di Indonesia (literatur hal. 40–183).

## Cakupan

| Metrik | Nilai |
|---|---|
| Zona Musim ter-ekstrak | 699 / 699 (100%) |
| Kabupaten/Kota ter-cover | 473 / 514 (92%) |
| ZOM ter-match ke kab/kota BPS | 675 / 699 (96.6%) |
| Provinsi | 34 (BMKG) / 37 (BPS pre-2022) |

## Komponen Dashboard

1. **Stats cards** — kab terpetakan, distribusi sifat musim (BN/N/AN), MAJU/MUNDUR vs normal, bulan paling umum
2. **Peta choropleth** kabupaten Indonesia, warna by Awal MK 2026 (Feb–Sep)
3. **Bar chart** distribusi awal MK per provinsi (stacked)
4. **Pie chart** sifat musim BN/N/AN
5. **Bar chart** perbandingan 2026 vs Normal Klimatologi 1991–2020
6. **Tabel detail** 473 baris, sortable per kolom + filter teks/provinsi/sifat

## Struktur Repository

```
.
├── index.html / dashboard.html    # Dashboard interaktif self-contained (~9 MB)
├── data/
│   ├── pmk2026_zom_prediksi.csv   # Tabel A: prediksi per ZOM (699 baris)
│   ├── pmk2026_zom_normal.csv     # Tabel B: klimatologi normal 1991-2020 (699 baris)
│   ├── pmk2026_zom_merged.csv     # A ⋈ B by ZOM
│   ├── pmk2026_kabupaten.csv      # Long format: 1577 baris (kab × ZOM)
│   └── unmatched_kabupaten.log    # 24 ZOM yang gagal match (mostly micro-island/kecamatan)
├── geo/
│   └── kabupaten_id.geojson       # 514 kabupaten BPS-aligned (sumber: eppofahmi/geojson-indonesia)
└── script/
    ├── 06_pmk_extract.py          # Ekstraksi PDF Tabel A & B (pdfplumber)
    ├── 07_pmk_normalize_kabupaten.py  # Long-format kab/ZOM
    ├── utils_kabupaten.py         # Master kab BPS + matcher
    └── 08_pmk_dashboard.py        # Build single-file Plotly HTML
```

## Reproduksi dari Nol

```bash
pip install -r requirements.txt

# Letakkan Buku-PMK26.pdf di direktori yang sama (153MB, dari bmkg.go.id)
# Lalu jalankan pipeline berurutan:
python3 script/06_pmk_extract.py --pdf Buku-PMK26.pdf --out data/
python3 script/07_pmk_normalize_kabupaten.py
python3 script/08_pmk_dashboard.py
```

Output `dashboard.html` siap di-host atau di-iframe.

## Catatan

- File PDF sumber (153MB) **tidak** disertakan di repo ini karena melebihi batas GitHub. Unduh dari situs resmi BMKG.
- Dashboard self-contained — Plotly.js dimuat dari CDN (`cdn.plot.ly`), sisanya inline.
- 92% coverage kabupaten karena beberapa ZOM BMKG memakai nama kecamatan/pulau (mis. "Pulau Jemaja" di Anambas, "Singkep" di Lingga) yang tidak otomatis ter-map ke nama kabupaten BPS. Lihat `data/unmatched_kabupaten.log`.

## Konteks Penelitian

Dashboard ini disusun sebagai bagian dari penelitian **RPJMD Subnasional** (Penajam Paser Utara, Kutai Kartanegara, Kab. Pekalongan, Kota Pekalongan) untuk menyediakan konteks iklim empiris ke analisis komitmen kebijakan iklim daerah.

## Lisensi & Atribusi

- **Data prediksi musim kemarau:** © BMKG (publik, sumber pemerintah).
- **GeoJSON kabupaten:** [eppofahmi/geojson-indonesia](https://github.com/eppofahmi/geojson-indonesia) (BPS-aligned).
- **Kode dashboard:** MIT License (lihat LICENSE).

## Kontak

Issue/saran silakan via GitHub Issues di repo ini.
