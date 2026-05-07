#!/usr/bin/env python3
"""
Pipeline RPJMD — Tahap 07: Normalisasi tabel ZOM ke level kabupaten.

Input:  Data/pmk2026_zom_merged.csv  (1 baris = 1 ZOM, 699 baris)
Output: Data/pmk2026_kabupaten.csv   (1 baris = 1 kabupaten × ZOM, long format)
        Data/unmatched_kabupaten.log (ZOM yang tidak match ke kabupaten BPS)

Strategi: untuk setiap ZOM, scan kolom `daerah_kabupaten` untuk kab/kota dari
provinsi BMKG bersangkutan. Pakai longest-name-first matching untuk hindari
false positive (mis. 'Bandung Barat' lebih dulu dari 'Bandung').

Jalankan:
    python3 Script/07_pmk_normalize_kabupaten.py
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils_kabupaten import (
    BMKG_TO_BPS_PROV,
    find_kabupaten_in_text,
    get_subarea_for_kabupaten,
    load_master,
)

DEFAULT_INPUT = Path("Data/pmk2026_zom_merged.csv")
DEFAULT_GEOJSON = Path("output_pmk2026/geo/kabupaten_id.geojson")
DEFAULT_OUTPUT = Path("Data/pmk2026_kabupaten.csv")
DEFAULT_LOG = Path("Data/unmatched_kabupaten.log")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--geojson", type=Path, default=DEFAULT_GEOJSON)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    args = parser.parse_args()

    print("=== NORMALISASI KE KABUPATEN ===")
    master = load_master(args.geojson)
    print(f"Master kab/kota BPS: {len(master)} entri")

    by_prov_id: dict[str, list[dict]] = {}
    for c in master:
        by_prov_id.setdefault(c["province_id"], []).append(c)

    with args.input.open(encoding="utf-8") as f:
        zom_rows = list(csv.DictReader(f))
    print(f"ZOM rows: {len(zom_rows)}")

    out_rows: list[dict] = []
    unmatched: list[tuple[str, str, str]] = []  # (zom, daerah, reason)
    matched_per_prov: Counter = Counter()
    unmatched_per_prov: Counter = Counter()

    for r in zom_rows:
        zom = r["zom"]
        prov_bmkg = zom.split("_")[0]
        prov_ids = BMKG_TO_BPS_PROV.get(prov_bmkg, [])
        if not prov_ids:
            unmatched.append((zom, r["daerah_kabupaten"], f"unknown BMKG prov: {prov_bmkg}"))
            unmatched_per_prov[prov_bmkg] += 1
            continue

        candidates: list[dict] = []
        for pid in prov_ids:
            candidates.extend(by_prov_id.get(pid, []))

        daerah = r["daerah_kabupaten"]
        matches = find_kabupaten_in_text(daerah, candidates)

        if not matches:
            unmatched.append((zom, daerah, "no kab matched"))
            unmatched_per_prov[prov_bmkg] += 1
            continue

        matched_per_prov[prov_bmkg] += len(matches)

        for m in matches:
            row = dict(r)  # salin semua kolom dari ZOM
            row.update({
                "kab_kode_bps": f"{m['province_id']}{m['kabkot_id']}",
                "kab_nama": m["name"],
                "kab_alt_nama": m["alt_name"],
                "kab_provinsi_bps": m["prov_name"],
                "kab_lat": m["latitude"],
                "kab_lon": m["longitude"],
                "kab_subarea": get_subarea_for_kabupaten(daerah, m["name_lower"]),
            })
            out_rows.append(row)

    # Tulis output
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if out_rows:
        fieldnames = list(out_rows[0].keys())
        with args.output.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(out_rows)
        print(f"\n[OK] {args.output.name}: {len(out_rows)} baris (kab×ZOM)")

    # Log unmatched
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open("w", encoding="utf-8") as f:
        f.write(f"Total unmatched ZOM: {len(unmatched)}\n\n")
        f.write("Per provinsi BMKG (unmatched ZOM count):\n")
        for k, v in sorted(unmatched_per_prov.items(), key=lambda x: -x[1]):
            f.write(f"  {k}: {v}\n")
        f.write("\n=== Detail ===\n")
        for zom, daerah, reason in unmatched:
            f.write(f"\n[{zom}] reason={reason}\n  daerah: {daerah}\n")
    print(f"[LOG] {args.log.name}: {len(unmatched)} ZOM tidak match")

    # Stats
    print("\n=== STATS ===")
    print(f"Unique kabupaten ter-cover: "
          f"{len({(r['kab_kode_bps']) for r in out_rows})}/514")
    print(f"Avg kab per ZOM: {len(out_rows)/max(1, len(zom_rows) - len(unmatched)):.2f}")
    print(f"Kab muncul di banyak ZOM (top 10):")
    kab_count = Counter(r["kab_nama"] for r in out_rows)
    for k, v in kab_count.most_common(10):
        print(f"  {k}: {v} ZOM")

    # Cross-check kabupaten studi
    print("\n=== Cross-check kabupaten studi RPJMD ===")
    studi = ["PENAJAM PASER UTARA", "KUTAI KARTANEGARA", "PEKALONGAN", "KOTA PEKALONGAN"]
    for kab in studi:
        rows = [r for r in out_rows if r["kab_nama"].upper() == kab]
        if rows:
            zoms = {r["zom"] for r in rows}
            print(f"  {kab}: {len(zoms)} ZOM ({sorted(zoms)})")
        else:
            print(f"  {kab}: TIDAK DITEMUKAN (cek matching)")


if __name__ == "__main__":
    main()
