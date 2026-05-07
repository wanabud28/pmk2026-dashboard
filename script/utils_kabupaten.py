"""Utilities untuk normalisasi nama kabupaten/kota dari teks BMKG ke master BPS.

Master BPS bersumber dari `output_pmk2026/geo/kabupaten_id.geojson` (514 kab/kota).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

# Pemetaan kode provinsi BMKG → kode BPS provinsi (pre-2022 split untuk Papua,
# karena GeoJSON kita pakai 37 provinsi pre-split).
BMKG_TO_BPS_PROV: dict[str, list[str]] = {
    "ACEH": ["11"],
    "SUMUT": ["12"],
    "SUMBAR": ["13"],
    "RIAU": ["14"],
    "JAMBI": ["15"],
    "SUMSEL": ["16"],
    "BENGKULU": ["17"],
    "LAMPUNG": ["18"],
    "BABEL": ["19"],
    "KEPRI": ["21"],
    "JABAR": ["32"],
    "JATENG": ["33"],
    "DIY": ["34"],
    "JATIM": ["35"],
    "BANTENDKI": ["31", "36"],
    "BALI": ["51"],
    "NTB": ["52"],
    "NTT": ["53"],
    "KALBAR": ["61"],
    "KALTENG": ["62"],
    "KALSEL": ["63"],
    "KALTIM": ["64"],
    "KALTARA": ["65"],
    "SULUT": ["71"],
    "SULTENG": ["72"],
    "SULSEL": ["73"],
    "SULTRA": ["74"],
    "GORONTALO": ["75"],
    "SULBAR": ["76"],
    "MALUKU": ["81"],
    "MALUT": ["82"],
    "PAPBAR": ["91"],
    "PAPUA": ["94"],
    "PAPSEL": ["94"],  # Papua Selatan (split 2022) — kab di sini sebelumnya bagian Papua
}

# Direktori arah yang sering muncul sebagai sufiks "bagian X"
DIRECTION_WORDS = {
    "utara", "selatan", "timur", "barat", "tengah",
    "tenggara", "barat daya", "timur laut", "barat laut",
    "ujung", "pesisir",
}


def load_master(geojson_path: Path) -> list[dict]:
    """Load master kab/kota dari GeoJSON. Return list of dicts dengan keys:
    province_id, kabkot_id, prov_name, name, alt_name, latitude, longitude,
    plus 'name_lower' dan 'tokens_for_match'."""
    data = json.loads(geojson_path.read_text(encoding="utf-8"))
    out = []
    for f in data["features"]:
        p = f["properties"]
        name = (p.get("name") or "").strip()
        if not name:
            continue
        out.append({
            "province_id": p["province_id"],
            "kabkot_id": p["kabkot_id"],
            "prov_name": p["prov_name"],
            "name": name,
            "alt_name": p.get("alt_name", ""),
            "latitude": p.get("latitude"),
            "longitude": p.get("longitude"),
            "name_lower": name.lower(),
            "is_kota": name.upper().startswith("KOTA "),
        })
    return out


def normalize_text(s: str) -> str:
    """Lowercase, strip extra whitespace, normalize 'kab.' → 'kabupaten'."""
    s = s.lower().strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\bkab\.\s*", "kabupaten ", s)
    return s


# Pola "bagian X" (single direction)
_BAGIAN_SINGLE_RE = re.compile(
    r"\bbagian\s+("
    r"barat\s*daya|timur\s*laut|barat\s*laut|tenggara|"
    r"utara|selatan|timur|barat|tengah|ujung|pesisir"
    r")\b"
)
# Strip prefiks scope: "sebagian", "seluruh", "sebagian kecil/besar"
_PREFIX_SCOPE_RE = re.compile(
    r"\b(?:sebagian\s+kecil|sebagian\s+besar|sebagian|seluruh)\b\s*",
    re.IGNORECASE,
)


def _name_variants(name_lower: str) -> list[str]:
    """Generate variasi ejaan: dengan/tanpa spasi, dengan/tanpa tanda hubung.
    Mis. 'labuhan batu' → ['labuhan batu', 'labuhanbatu']."""
    variants = {name_lower}
    no_space = name_lower.replace(" ", "")
    if no_space != name_lower:
        variants.add(no_space)
    no_hyphen = name_lower.replace("-", " ")
    if no_hyphen != name_lower:
        variants.add(no_hyphen)
        variants.add(no_hyphen.replace(" ", ""))
    return list(variants)


def find_kabupaten_in_text(
    text: str,
    candidates: list[dict],
) -> list[dict]:
    """Cari kab/kota mana yang muncul di `text` berdasarkan `candidates` (list
    pre-filtered untuk provinsi BMKG bersangkutan).

    Return list of matched candidate dicts (unique), prioritas longest-name-first
    untuk hindari false-positive (mis. 'Bandung Barat' lebih dulu dari 'Bandung').
    """
    text_norm = normalize_text(text)

    # Sort kandidat dari nama terpanjang ke terpendek
    sorted_cands = sorted(
        candidates,
        key=lambda c: (-len(c["name_lower"].split()), -len(c["name_lower"])),
    )

    matched: list[dict] = []
    matched_ids: set[str] = set()
    consumed = text_norm

    for c in sorted_cands:
        for variant in _name_variants(c["name_lower"]):
            pattern = r"\b" + re.escape(variant) + r"\b"
            if re.search(pattern, consumed):
                kid = f"{c['province_id']}{c['kabkot_id']}"
                if kid not in matched_ids:
                    matched.append(c)
                    matched_ids.add(kid)
                consumed = re.sub(pattern, " ", consumed)
                break  # match satu variant sudah cukup

    # Edge case: untuk "Kota X" yang muncul tanpa prefix "kota " di teks tapi
    # disebut sebagai "X" — dia tidak akan match karena kita strict-match
    # "kota x". Untuk kasus seperti "Banda Aceh" (Kota Banda Aceh), pengguna
    # BMKG seringnya menulis "Kota Banda Aceh" eksplisit, jadi aman.

    return matched


def split_subareas(text: str) -> list[str]:
    """Pisah string daerah jadi chunk per kabupaten. BMKG seringnya memisahkan
    dengan koma dan/atau ' dan '. Kita pakai split kasar saja karena matching
    kab name yang sebenarnya pakai substring di seluruh string."""
    text = re.sub(r"\s+dan\s+", ", ", text, flags=re.IGNORECASE)
    return [c.strip() for c in text.split(",") if c.strip()]


def get_subarea_for_kabupaten(text: str, kab_name_lower: str) -> str:
    """Ekstrak deskripsi sub-area (mis. 'bagian utara') untuk satu kabupaten dari
    string daerah penuh. Best effort — tidak kritis untuk dashboard."""
    text_norm = normalize_text(text)
    chunks = split_subareas(text_norm)
    for ch in chunks:
        if kab_name_lower in ch:
            after = ch.split(kab_name_lower, 1)[1].strip()
            return after.strip(",.")
    return ""
