#!/usr/bin/env python3
"""
Pipeline RPJMD — Tahap 06: Ekstraksi Tabel Prediksi Musim Kemarau 2026 (BMKG).

Sumber: Data/Buku-PMK26.pdf — dokumen resmi BMKG, 341 halaman.
- Tabel A "Prediksi Musim Kemarau 2026 di Indonesia" (file pages 48–115)
  Setiap baris = satu ZOM (Zona Musim). Total 699 ZOM.
- Tabel B "Tabel Normal Musim Kemarau Periode 1991–2020" (file pages 164–183)
  Klimatologi normal per ZOM (MK1, MK2, atau Zona 1 Musim).

Output:
    Data/pmk2026_zom_prediksi.csv
    Data/pmk2026_zom_normal.csv
    Data/pmk2026_zom_merged.csv

Jalankan:
    python3 Script/06_pmk_extract.py
"""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path
from typing import Optional

import pdfplumber

DEFAULT_PDF = Path("Data/Buku-PMK26.pdf")
DEFAULT_OUT_DIR = Path("Data")

PAGE_RANGE_TABEL_A = (48, 115)
PAGE_RANGE_TABEL_B = (164, 183)

ZOM_CODE_RE = re.compile(r"^[A-Z]+_\s*\d+$")
ROW_START_RE = re.compile(r"^\s*(\d+)\s+([A-Z]+_\s*\d+)\s+(.*)$")


def normalize_zom(zom: str) -> str:
    """Normalize ZOM code — beberapa baris di PDF punya spasi setelah underscore
    (mis. 'JABAR_ 01' → 'JABAR_01')."""
    return re.sub(r"\s+", "", zom)


def clean_cell(cell: Optional[str]) -> str:
    if cell is None:
        return ""
    return cell.replace("\n", " ").strip()


def extract_tabel_a(pdf: pdfplumber.PDF, page_start: int, page_end: int) -> list[dict]:
    """Tabel A: prediksi musim kemarau 2026 per ZOM."""
    rows: list[dict] = []
    for p_idx in range(page_start - 1, page_end):
        page = pdf.pages[p_idx]
        tables = page.extract_tables()
        if not tables:
            continue
        for tbl in tables:
            for raw_row in tbl:
                if not raw_row or len(raw_row) < 11:
                    continue
                no = clean_cell(raw_row[0])
                zom = clean_cell(raw_row[1])
                if not no.isdigit() or not ZOM_CODE_RE.match(zom):
                    continue
                rows.append({
                    "no": int(no),
                    "zom": normalize_zom(zom),
                    "daerah_kabupaten": clean_cell(raw_row[2]),
                    "awal_musim": clean_cell(raw_row[3]),
                    "perbandingan_awal_normal": clean_cell(raw_row[4]),
                    "sifat_musim": clean_cell(raw_row[5]),
                    "puncak_musim": clean_cell(raw_row[6]),
                    "perbandingan_puncak_normal": clean_cell(raw_row[7]),
                    "panjang_musim_dasarian": clean_cell(raw_row[8]),
                    "perbandingan_panjang_normal": clean_cell(raw_row[9]),
                    "sifat_musim_mar_agt": clean_cell(raw_row[10]) if len(raw_row) > 10 else "",
                    "hujan_terendah_mar_agt": clean_cell(raw_row[11]) if len(raw_row) > 11 else "",
                    "perbandingan_hujan_terendah": clean_cell(raw_row[12]) if len(raw_row) > 12 else "",
                    "page": p_idx + 1,
                })
    return rows


PERIOD_SUFFIX_RE = re.compile(r"^(I{1,3})\s+(\d+)$")


def fix_durasi(period: str, durasi: str) -> tuple[str, str]:
    """Tabel B sometimes places trailing 'I/II/III' (period suffix) into the
    durasi column. Detect and re-merge."""
    m = PERIOD_SUFFIX_RE.match(durasi)
    if m and period and period.rstrip().endswith(("- I", "- II", "- III", "-")):
        suffix, real_durasi = m.group(1), m.group(2)
        period_fixed = period.rstrip()
        if not period_fixed.endswith(suffix):
            if period_fixed.endswith("-"):
                period_fixed = f"{period_fixed} {suffix}"
            else:
                period_fixed = period_fixed + suffix[len(period_fixed.rsplit(' ', 1)[-1]):]
        return period_fixed, real_durasi
    return period, durasi


def extract_tabel_b(pdf: pdfplumber.PDF, page_start: int, page_end: int) -> list[dict]:
    """Tabel B: normal klimatologi 1991-2020. Pakai text-based parsing karena
    table extraction punya artefak kolom yang sulit dibersihkan otomatis."""
    rows: list[dict] = []
    for p_idx in range(page_start - 1, page_end):
        page = pdf.pages[p_idx]
        text = page.extract_text() or ""
        lines = text.split("\n")
        for line in lines:
            m = ROW_START_RE.match(line)
            if not m:
                continue
            no = int(m.group(1))
            zom = normalize_zom(m.group(2))
            rest = m.group(3).strip()
            parsed = parse_tabel_b_row(rest)
            if parsed is None:
                continue
            parsed.update({"no_nasional": no, "zom": zom, "page": p_idx + 1})
            rows.append(parsed)
    return rows


TIPE_MUSIM_RE = re.compile(r"^(MON-\d|EKT-\d|LOK-\d)\s+(.*)$")
PERIODE_RE = re.compile(
    r"^(JAN|FEB|MAR|APR|MEI|JUN|JUL|AGT|SEP|OKT|NOV|DES)\s+(I{1,3})\s+-\s+"
    r"(JAN|FEB|MAR|APR|MEI|JUN|JUL|AGT|SEP|OKT|NOV|DES)\s+(I{1,3})\s+(\d+)\s+(\d+\s*-\s*\d+)\s*(.*)$"
)
RANGE_ONLY_RE = re.compile(r"^(\d+\s*-\s*\d+)\s*$")


def parse_tabel_b_row(rest: str) -> Optional[dict]:
    """Format baris Tabel B (text):
        <TIPE> [<MK1 PERIODE> <DURASI> <CH1>] [<MK2 PERIODE> <DURASI> <CH2>] [<CH MAR-AGT>]

    Banyak ZOM hanya punya MK1, atau hanya CH MAR-AGT (zona 1 musim equatorial).
    """
    m = TIPE_MUSIM_RE.match(rest)
    if not m:
        return None
    tipe = m.group(1)
    body = m.group(2).strip()

    out = {
        "tipe_musim": tipe,
        "mk1_periode": "", "mk1_durasi": "", "mk1_curah_hujan": "",
        "mk2_periode": "", "mk2_durasi": "", "mk2_curah_hujan": "",
        "curah_hujan_mar_agt": "",
    }

    # Kasus zona 1 musim: hanya range curah hujan MAR-AGT
    only_range = RANGE_ONLY_RE.match(body)
    if only_range:
        out["curah_hujan_mar_agt"] = only_range.group(1).replace(" ", "")
        return out

    # Coba parse MK1
    mk1 = PERIODE_RE.match(body)
    if not mk1:
        return out  # tidak terparse sempurna; biar fallback CSV mentah
    out["mk1_periode"] = f"{mk1.group(1)} {mk1.group(2)} - {mk1.group(3)} {mk1.group(4)}"
    out["mk1_durasi"] = mk1.group(5)
    out["mk1_curah_hujan"] = mk1.group(6).replace(" ", "")
    rest2 = mk1.group(7).strip()

    if not rest2:
        return out

    # Coba parse MK2
    mk2 = PERIODE_RE.match(rest2)
    if mk2:
        out["mk2_periode"] = f"{mk2.group(1)} {mk2.group(2)} - {mk2.group(3)} {mk2.group(4)}"
        out["mk2_durasi"] = mk2.group(5)
        out["mk2_curah_hujan"] = mk2.group(6).replace(" ", "")
        return out

    # Mungkin hanya CH MAR-AGT tersisa
    only = RANGE_ONLY_RE.match(rest2)
    if only:
        out["curah_hujan_mar_agt"] = only.group(1).replace(" ", "")
    return out


def write_csv(rows: list[dict], out_path: Path) -> None:
    if not rows:
        print(f"  [WARN] Tidak ada baris untuk {out_path.name}")
        return
    fieldnames = list(rows[0].keys())
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  [OK] {out_path.name}: {len(rows)} baris")


def merge_a_b(a_rows: list[dict], b_rows: list[dict]) -> list[dict]:
    """Join by zom code."""
    b_by_zom = {r["zom"]: r for r in b_rows}
    merged = []
    for a in a_rows:
        b = b_by_zom.get(a["zom"], {})
        out = {**a}
        out.update({
            "tipe_musim": b.get("tipe_musim", ""),
            "mk1_periode_normal": b.get("mk1_periode", ""),
            "mk1_durasi_normal": b.get("mk1_durasi", ""),
            "mk1_curah_hujan_normal": b.get("mk1_curah_hujan", ""),
            "mk2_periode_normal": b.get("mk2_periode", ""),
            "mk2_durasi_normal": b.get("mk2_durasi", ""),
            "mk2_curah_hujan_normal": b.get("mk2_curah_hujan", ""),
            "curah_hujan_mar_agt_normal": b.get("curah_hujan_mar_agt", ""),
        })
        merged.append(out)
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    if not args.pdf.is_file():
        raise FileNotFoundError(f"PDF tidak ditemukan: {args.pdf}")
    args.out.mkdir(parents=True, exist_ok=True)

    print(f"=== EKSTRAKSI PMK 2026 ({args.pdf.name}) ===")
    with pdfplumber.open(str(args.pdf)) as pdf:
        print(f"Total halaman PDF: {len(pdf.pages)}")

        print(f"\n[1/3] Tabel A — Prediksi MK 2026 (pages {PAGE_RANGE_TABEL_A[0]}–{PAGE_RANGE_TABEL_A[1]})")
        a_rows = extract_tabel_a(pdf, *PAGE_RANGE_TABEL_A)
        print(f"  Total ZOM ter-ekstrak: {len(a_rows)}")
        write_csv(a_rows, args.out / "pmk2026_zom_prediksi.csv")

        print(f"\n[2/3] Tabel B — Normal MK 1991-2020 (pages {PAGE_RANGE_TABEL_B[0]}–{PAGE_RANGE_TABEL_B[1]})")
        b_rows = extract_tabel_b(pdf, *PAGE_RANGE_TABEL_B)
        print(f"  Total ZOM ter-ekstrak: {len(b_rows)}")
        write_csv(b_rows, args.out / "pmk2026_zom_normal.csv")

        print(f"\n[3/3] Merge A ⋈ B by ZOM")
        merged = merge_a_b(a_rows, b_rows)
        write_csv(merged, args.out / "pmk2026_zom_merged.csv")

    print("\n=== SELESAI ===")


if __name__ == "__main__":
    main()
