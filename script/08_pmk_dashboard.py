#!/usr/bin/env python3
"""
Pipeline RPJMD — Tahap 08: Dashboard interaktif Prediksi Musim Kemarau 2026.

Input:  Data/pmk2026_kabupaten.csv  (long format: kab × ZOM)
        output_pmk2026/geo/kabupaten_id.geojson
Output: output_pmk2026/dashboard.html  (single-file Plotly self-contained)

Komponen:
1. Peta choropleth kabupaten Indonesia, warna per Awal Musim Kemarau
2. Bar chart distribusi awal MK per provinsi
3. Bar chart sifat musim (BN/N/AN) per provinsi
4. Tabel detail per kabupaten (filterable via dropdown)
5. Histogram perbandingan 2026 vs Normal (perb_awal_normal: MAJU/SAMA/MUNDUR)

Jalankan:
    python3 Script/08_pmk_dashboard.py
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

DEFAULT_KAB = Path("Data/pmk2026_kabupaten.csv")
DEFAULT_GEOJSON = Path("output_pmk2026/geo/kabupaten_id.geojson")
DEFAULT_OUT = Path("output_pmk2026/dashboard.html")

BULAN_ORDER = ["JAN", "FEB", "MAR", "APR", "MEI", "JUN", "JUL", "AGT", "SEP", "OKT", "NOV", "DES"]
DASARIAN_ORDER = ["I", "II", "III"]
BULAN_FULL = {
    "JAN": "Januari", "FEB": "Februari", "MAR": "Maret", "APR": "April",
    "MEI": "Mei", "JUN": "Juni", "JUL": "Juli", "AGT": "Agustus",
    "SEP": "September", "OKT": "Oktober", "NOV": "November", "DES": "Desember",
}

SIFAT_LABEL = {
    "AN": "Atas Normal (lebih basah)",
    "N": "Normal",
    "BN": "Bawah Normal (lebih kering)",
}

# Skala warna: APR (cepat) → AGT (lambat)
BULAN_COLORS = {
    "FEB": "#67001f", "MAR": "#b2182b", "APR": "#d6604d",
    "MEI": "#f4a582", "JUN": "#92c5de", "JUL": "#4393c3",
    "AGT": "#2166ac", "SEP": "#053061",
    "SUDAH MK": "#525252",
    "ZONA 1 MUSIM": "#e5e5e5",
}


def parse_awal_musim(s: str) -> tuple[str, int]:
    """Parse 'MEI II' → ('MEI', 2). 'SUDAH MK' → ('SUDAH MK', 0). Empty → ('', 0)."""
    s = (s or "").strip().upper()
    if not s:
        return ("", 0)
    if s.startswith("SUDAH"):
        return ("SUDAH MK", 0)
    parts = s.split()
    bulan = parts[0]
    das = parts[1] if len(parts) > 1 else "I"
    das_n = {"I": 1, "II": 2, "III": 3}.get(das, 0)
    return (bulan, das_n)


def awal_musim_ordinal(bulan: str, das: int) -> int:
    """Skor 1-36: JAN I=1, MAR I=7, JUN II=17, dll. SUDAH MK = 0. Empty = -1."""
    if not bulan:
        return -1
    if bulan == "SUDAH MK":
        return 0
    if bulan not in BULAN_ORDER:
        return -1
    return BULAN_ORDER.index(bulan) * 3 + das


def aggregate_per_kabupaten(rows: list[dict]) -> list[dict]:
    """Satu kab bisa ada di beberapa ZOM. Aggregate ke level kab dengan
    earliest awal MK (paling cepat masuk kemarau). Tetap simpan info ZOM
    untuk hover."""
    by_kab: dict[str, dict] = {}
    for r in rows:
        kid = r["kab_kode_bps"]
        bulan, das = parse_awal_musim(r["awal_musim"])
        ordinal = awal_musim_ordinal(bulan, das)
        if kid not in by_kab:
            by_kab[kid] = {
                "kab_kode_bps": kid,
                "kab_nama": r["kab_nama"],
                "kab_alt_nama": r["kab_alt_nama"],
                "kab_provinsi_bps": r["kab_provinsi_bps"],
                "kab_lat": float(r["kab_lat"]) if r["kab_lat"] else None,
                "kab_lon": float(r["kab_lon"]) if r["kab_lon"] else None,
                "earliest_bulan": bulan,
                "earliest_das": das,
                "earliest_ordinal": ordinal,
                "awal_musim_str": r["awal_musim"],
                "sifat_musim": r["sifat_musim"],
                "puncak_musim": r["puncak_musim"],
                "panjang_musim_dasarian": r["panjang_musim_dasarian"],
                "perbandingan_awal_normal": r["perbandingan_awal_normal"],
                "tipe_musim": r.get("tipe_musim", ""),
                "zom_list": [r["zom"]],
                "n_zom": 1,
            }
        else:
            by_kab[kid]["zom_list"].append(r["zom"])
            by_kab[kid]["n_zom"] += 1
            # Update if this ZOM punya awal MK lebih cepat (tapi tetap valid)
            cur_ord = by_kab[kid]["earliest_ordinal"]
            if ordinal > 0 and (cur_ord <= 0 or ordinal < cur_ord):
                by_kab[kid].update({
                    "earliest_bulan": bulan,
                    "earliest_das": das,
                    "earliest_ordinal": ordinal,
                    "awal_musim_str": r["awal_musim"],
                    "sifat_musim": r["sifat_musim"],
                    "puncak_musim": r["puncak_musim"],
                    "panjang_musim_dasarian": r["panjang_musim_dasarian"],
                    "perbandingan_awal_normal": r["perbandingan_awal_normal"],
                })
    out = list(by_kab.values())
    for r in out:
        r["zom_list"] = ", ".join(r["zom_list"])
    return out


def build_choropleth(kab_data: list[dict], geojson: dict) -> go.Figure:
    """Choropleth peta kabupaten. Featureidkey pakai mhid yang format
    'NNNN:idx' — kita harus join via kabkot_id+province_id."""
    # Buat lookup feature → BPS code
    feature_kid_map = {}
    for f in geojson["features"]:
        p = f["properties"]
        kid = f"{p['province_id']}{p['kabkot_id']}"
        f["properties"]["bps_kode"] = kid
        feature_kid_map[kid] = f

    # Keep semua features, attach data jika ada
    data_by_kid = {r["kab_kode_bps"]: r for r in kab_data}

    locations = []
    z_vals = []
    text_lines = []
    custom_arr = []
    for f in geojson["features"]:
        kid = f["properties"]["bps_kode"]
        locations.append(kid)
        d = data_by_kid.get(kid)
        if d:
            z_vals.append(d["earliest_ordinal"] if d["earliest_ordinal"] > 0 else None)
            sifat_label = SIFAT_LABEL.get(d["sifat_musim"], d["sifat_musim"] or "—")
            text_lines.append(
                f"<b>{d['kab_nama'].title()}</b><br>"
                f"Provinsi: {d['kab_provinsi_bps'].title()}<br>"
                f"Awal MK 2026: <b>{d['awal_musim_str'] or '—'}</b><br>"
                f"Sifat musim: {sifat_label}<br>"
                f"Puncak MK: {d['puncak_musim'] or '—'}<br>"
                f"Panjang MK: {d['panjang_musim_dasarian'] or '—'} dasarian<br>"
                f"Perbandingan vs normal: {d['perbandingan_awal_normal'] or '—'}<br>"
                f"Tipe musim: {d['tipe_musim'] or '—'}<br>"
                f"ZOM ({d['n_zom']}): {d['zom_list']}"
            )
            custom_arr.append([d["kab_nama"], d["kab_provinsi_bps"], d["awal_musim_str"]])
        else:
            z_vals.append(None)
            kab_name = f["properties"].get("name", "—")
            text_lines.append(
                f"<b>{str(kab_name).title()}</b><br>(tidak terpetakan ke ZOM)"
            )
            custom_arr.append([kab_name, "", ""])

    fig = go.Figure(go.Choropleth(
        geojson=geojson,
        locations=locations,
        z=z_vals,
        featureidkey="properties.bps_kode",
        colorscale="RdYlBu",
        zmin=4,   # FEB I
        zmax=27,  # SEP I
        marker_line_color="white",
        marker_line_width=0.3,
        colorbar=dict(
            title=dict(text="Awal Musim<br>Kemarau 2026", side="right"),
            tickvals=[4, 7, 10, 13, 16, 19, 22, 25],
            ticktext=["FEB", "MAR", "APR", "MEI", "JUN", "JUL", "AGT", "SEP"],
        ),
        text=text_lines,
        hoverinfo="text",
    ))
    fig.update_geos(
        fitbounds="locations",
        visible=False,
        projection_type="mercator",
        bgcolor="rgba(0,0,0,0)",
    )
    fig.update_layout(
        title=dict(
            text="<b>Peta Prediksi Awal Musim Kemarau 2026</b><br>"
                 "<sup>Hover kabupaten untuk detail. Sumber: BMKG (Buku PMK 2026)</sup>",
            x=0.5, xanchor="center",
        ),
        margin=dict(l=0, r=0, t=80, b=0),
        height=580,
        paper_bgcolor="white",
    )
    return fig


def build_bar_per_provinsi(kab_data: list[dict]) -> go.Figure:
    """Bar chart: distribusi awal MK (per bulan) per provinsi."""
    # Group by prov, by bulan
    counts: dict[str, Counter] = defaultdict(Counter)
    for r in kab_data:
        prov = r["kab_provinsi_bps"].title()
        bulan = r["earliest_bulan"] or "Belum/N.A."
        counts[prov][bulan] += 1

    bulan_categories = ["FEB", "MAR", "APR", "MEI", "JUN", "JUL", "AGT", "SEP", "SUDAH MK", "Belum/N.A."]
    provs = sorted(counts.keys())

    fig = go.Figure()
    for bulan in bulan_categories:
        ys = [counts[p].get(bulan, 0) for p in provs]
        if sum(ys) == 0:
            continue
        fig.add_trace(go.Bar(
            name=bulan, x=provs, y=ys,
            marker_color=BULAN_COLORS.get(bulan, "#cccccc"),
            hovertemplate="<b>%{x}</b><br>" + bulan + ": %{y} kab<extra></extra>",
        ))
    fig.update_layout(
        title="<b>Distribusi Awal Musim Kemarau per Provinsi (jumlah kabupaten)</b>",
        barmode="stack",
        xaxis_tickangle=-45,
        height=480,
        margin=dict(l=40, r=20, t=80, b=140),
        legend=dict(orientation="h", yanchor="bottom", y=-0.45, xanchor="center", x=0.5),
        paper_bgcolor="white",
        plot_bgcolor="white",
        yaxis=dict(gridcolor="#eee"),
    )
    return fig


def build_comparison(kab_data: list[dict]) -> go.Figure:
    """Bar chart: distribusi perbandingan 2026 vs normal (MAJU/SAMA/MUNDUR)."""
    cat_order = ["MAJU 3", "MAJU 2", "MAJU 1", "SAMA", "MUNDUR 1", "MUNDUR 2", "MUNDUR 3", "SUDAH MK"]
    counts: Counter = Counter()
    for r in kab_data:
        v = (r["perbandingan_awal_normal"] or "").strip().upper()
        if not v:
            counts["TIDAK ADA DATA"] += 1
            continue
        # Normalize "MAJU >= 3" / "MUNDUR >= 3"
        v = re.sub(r">\s*=\s*", "", v)
        v = re.sub(r"\s+", " ", v).strip()
        # Bucket: ambil "MAJU N" / "MUNDUR N" / "SAMA" / "SUDAH MK"
        m = re.match(r"(MAJU|MUNDUR)\s+(\d+)", v)
        if m:
            n = int(m.group(2))
            n = min(n, 3)
            counts[f"{m.group(1)} {n}"] += 1
        elif v == "SAMA":
            counts["SAMA"] += 1
        elif "SUDAH" in v:
            counts["SUDAH MK"] += 1
        else:
            counts[v] += 1

    cats = [c for c in cat_order if c in counts]
    if "TIDAK ADA DATA" in counts:
        cats.append("TIDAK ADA DATA")

    color_map = {
        "MAJU 3": "#67001f", "MAJU 2": "#b2182b", "MAJU 1": "#d6604d",
        "SAMA": "#888888",
        "MUNDUR 1": "#92c5de", "MUNDUR 2": "#2166ac", "MUNDUR 3": "#053061",
        "SUDAH MK": "#525252", "TIDAK ADA DATA": "#cccccc",
    }
    fig = go.Figure([go.Bar(
        x=cats, y=[counts[c] for c in cats],
        marker_color=[color_map.get(c, "#888") for c in cats],
        text=[counts[c] for c in cats],
        textposition="outside",
        hovertemplate="%{x}: %{y} kab<extra></extra>",
    )])
    fig.update_layout(
        title="<b>Perbandingan Awal MK 2026 terhadap Normal Klimatologi (1991–2020)</b><br>"
              "<sup>MAJU = lebih cepat dari normal · MUNDUR = lebih lambat · SAMA = sesuai normal</sup>",
        height=400,
        margin=dict(l=40, r=20, t=100, b=60),
        paper_bgcolor="white",
        plot_bgcolor="white",
        yaxis=dict(title="Jumlah kabupaten", gridcolor="#eee"),
    )
    return fig


def build_sifat_chart(kab_data: list[dict]) -> go.Figure:
    """Pie chart sifat musim BN/N/AN."""
    counts: Counter = Counter()
    for r in kab_data:
        s = (r["sifat_musim"] or "").strip()
        if not s:
            counts["Tidak ada data"] += 1
        else:
            counts[SIFAT_LABEL.get(s, s)] += 1

    labels = list(counts.keys())
    values = [counts[l] for l in labels]
    color_map = {
        "Atas Normal (lebih basah)": "#1f77b4",
        "Normal": "#888888",
        "Bawah Normal (lebih kering)": "#d62728",
        "Tidak ada data": "#cccccc",
    }
    colors = [color_map.get(l, "#cccccc") for l in labels]
    fig = go.Figure([go.Pie(
        labels=labels, values=values,
        marker=dict(colors=colors),
        textinfo="label+percent",
        hovertemplate="<b>%{label}</b><br>%{value} kab (%{percent})<extra></extra>",
    )])
    fig.update_layout(
        title="<b>Sifat Musim Kemarau 2026</b>",
        height=380,
        margin=dict(l=20, r=20, t=80, b=40),
        paper_bgcolor="white",
        showlegend=False,
    )
    return fig


def build_table_html(kab_data: list[dict]) -> str:
    """Render tabel HTML sortable (pakai tag table biasa, gaya CSS minimal,
    + kontrol filter via JavaScript inline)."""
    sorted_kab = sorted(
        kab_data,
        key=lambda r: (r["kab_provinsi_bps"], r["kab_nama"]),
    )
    rows_html = []
    for r in sorted_kab:
        rows_html.append(
            "<tr>"
            f"<td>{html.escape(r['kab_provinsi_bps'].title())}</td>"
            f"<td>{html.escape(r['kab_nama'].title())}</td>"
            f"<td>{html.escape(r['awal_musim_str'] or '—')}</td>"
            f"<td>{html.escape(r['perbandingan_awal_normal'] or '—')}</td>"
            f"<td>{html.escape(SIFAT_LABEL.get(r['sifat_musim'], r['sifat_musim'] or '—'))}</td>"
            f"<td>{html.escape(r['puncak_musim'] or '—')}</td>"
            f"<td>{html.escape(r['panjang_musim_dasarian'] or '—')}</td>"
            f"<td>{html.escape(r['tipe_musim'] or '—')}</td>"
            f"<td>{html.escape(r['zom_list'])}</td>"
            "</tr>"
        )
    table_html = (
        '<table id="dataTable">'
        '<thead><tr>'
        '<th>Provinsi</th><th>Kabupaten/Kota</th>'
        '<th>Awal MK 2026</th><th>vs Normal</th>'
        '<th>Sifat Musim</th><th>Puncak MK</th>'
        '<th>Panjang (dasarian)</th><th>Tipe Musim</th>'
        '<th>ZOM</th>'
        '</tr></thead>'
        '<tbody>' + "".join(rows_html) + '</tbody></table>'
    )
    return table_html


def render_html(figs: dict, table_html: str, summary: dict) -> str:
    """Compose dashboard HTML."""
    # Ambil HTML untuk tiap figure (CDN plotly.js, sertakan sekali saja)
    map_html = figs["map"].to_html(full_html=False, include_plotlyjs="cdn", div_id="fig-map")
    bar_html = figs["bar_prov"].to_html(full_html=False, include_plotlyjs=False, div_id="fig-bar")
    cmp_html = figs["comparison"].to_html(full_html=False, include_plotlyjs=False, div_id="fig-cmp")
    pie_html = figs["sifat"].to_html(full_html=False, include_plotlyjs=False, div_id="fig-pie")

    page = f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<title>Prediksi Musim Kemarau 2026 — Indonesia (BMKG)</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Dashboard interaktif Prediksi Musim Kemarau 2026 di Indonesia berdasarkan Buku PMK 2026 BMKG. 514 kabupaten/kota, 699 zona musim.">
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    margin: 0; background: #fafafa; color: #1a1a1a;
  }}
  .container {{ max-width: 1400px; margin: 0 auto; padding: 24px; }}
  h1 {{ font-size: 28px; margin: 0 0 4px 0; }}
  .subtitle {{ color: #666; font-size: 14px; margin-bottom: 24px; }}
  .stats-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 12px; margin-bottom: 24px;
  }}
  .stat-card {{
    background: white; padding: 16px; border-radius: 8px;
    border: 1px solid #e5e5e5; box-shadow: 0 1px 2px rgba(0,0,0,0.04);
  }}
  .stat-value {{ font-size: 24px; font-weight: 700; color: #1a73e8; }}
  .stat-label {{ font-size: 12px; color: #666; margin-top: 4px; }}
  .panel {{
    background: white; border: 1px solid #e5e5e5; border-radius: 8px;
    padding: 16px; margin-bottom: 16px;
    box-shadow: 0 1px 2px rgba(0,0,0,0.04);
  }}
  .row {{ display: grid; grid-template-columns: 2fr 1fr; gap: 16px; }}
  @media (max-width: 900px) {{ .row {{ grid-template-columns: 1fr; }} }}
  table {{
    width: 100%; border-collapse: collapse; font-size: 13px;
  }}
  th, td {{ padding: 6px 8px; text-align: left; border-bottom: 1px solid #eee; }}
  th {{
    background: #f5f5f5; cursor: pointer; user-select: none;
    position: sticky; top: 0; z-index: 1;
  }}
  th:hover {{ background: #e8e8e8; }}
  tr:hover {{ background: #fafafa; }}
  .table-controls {{
    display: flex; gap: 8px; align-items: center; margin-bottom: 12px;
    flex-wrap: wrap;
  }}
  .table-controls input, .table-controls select {{
    padding: 6px 10px; border: 1px solid #ddd; border-radius: 4px;
    font-size: 13px;
  }}
  .table-wrap {{ max-height: 600px; overflow: auto; border: 1px solid #eee; border-radius: 4px; }}
  footer {{ text-align: center; color: #999; font-size: 12px; padding: 24px 0; }}
  a {{ color: #1a73e8; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>
<div class="container">
  <h1>🌤️ Prediksi Musim Kemarau 2026 — Indonesia</h1>
  <div class="subtitle">
    Sumber: <b>Buku PMK 2026 BMKG</b> · Cakupan: {summary['n_kab']} kabupaten/kota dari {summary['n_kab_total']} ·
    {summary['n_zom']} Zona Musim · Diperbarui: {summary['build_date']}
  </div>

  <div class="stats-grid">
    <div class="stat-card">
      <div class="stat-value">{summary['n_kab']}</div>
      <div class="stat-label">Kabupaten/kota terpetakan</div>
    </div>
    <div class="stat-card">
      <div class="stat-value">{summary['n_kab_bn']}</div>
      <div class="stat-label">Sifat MK Bawah Normal (lebih kering)</div>
    </div>
    <div class="stat-card">
      <div class="stat-value">{summary['n_kab_maju']}</div>
      <div class="stat-label">MK 2026 lebih cepat dari normal</div>
    </div>
    <div class="stat-card">
      <div class="stat-value">{summary['n_kab_mundur']}</div>
      <div class="stat-label">MK 2026 lebih lambat dari normal</div>
    </div>
    <div class="stat-card">
      <div class="stat-value">{summary['n_kab_sudah_mk']}</div>
      <div class="stat-label">Sudah masuk MK</div>
    </div>
    <div class="stat-card">
      <div class="stat-value">{summary['mode_bulan']}</div>
      <div class="stat-label">Bulan awal MK paling umum</div>
    </div>
  </div>

  <div class="panel">{map_html}</div>

  <div class="row">
    <div class="panel">{bar_html}</div>
    <div class="panel">{pie_html}</div>
  </div>

  <div class="panel">{cmp_html}</div>

  <div class="panel">
    <h2 style="margin-top:0">📋 Tabel Detail per Kabupaten</h2>
    <div class="table-controls">
      <input type="text" id="searchBox" placeholder="Cari kabupaten / provinsi..." style="flex:1; min-width:200px">
      <select id="provFilter">
        <option value="">Semua Provinsi</option>
        {''.join(f'<option value="{html.escape(p)}">{html.escape(p)}</option>' for p in summary['provinsi_list'])}
      </select>
      <select id="sifatFilter">
        <option value="">Semua Sifat MK</option>
        <option value="Atas Normal">Atas Normal</option>
        <option value="Normal">Normal</option>
        <option value="Bawah Normal">Bawah Normal</option>
      </select>
      <span id="rowCount" style="color:#666;font-size:13px"></span>
    </div>
    <div class="table-wrap">{table_html}</div>
  </div>

  <footer>
    Dashboard ini disusun untuk mendukung penelitian RPJMD subnasional ·
    Data: <a href="https://www.bmkg.go.id" target="_blank">BMKG</a> ·
    Peta: <a href="https://github.com/eppofahmi/geojson-indonesia" target="_blank">GeoJSON Indonesia (eppofahmi)</a>
  </footer>
</div>

<script>
// === Tabel: filter & sort ===
(function() {{
  const tbl = document.getElementById('dataTable');
  if (!tbl) return;
  const tbody = tbl.tBodies[0];
  const allRows = Array.from(tbody.querySelectorAll('tr'));
  const search = document.getElementById('searchBox');
  const prov = document.getElementById('provFilter');
  const sifat = document.getElementById('sifatFilter');
  const counter = document.getElementById('rowCount');

  function applyFilter() {{
    const q = search.value.toLowerCase().trim();
    const pv = prov.value.trim();
    const sv = sifat.value.trim();
    let visible = 0;
    allRows.forEach(row => {{
      const cells = row.cells;
      const provText = cells[0].textContent;
      const sifatText = cells[4].textContent;
      const fullText = row.textContent.toLowerCase();
      let show = true;
      if (q && !fullText.includes(q)) show = false;
      if (pv && provText !== pv) show = false;
      if (sv && !sifatText.includes(sv)) show = false;
      row.style.display = show ? '' : 'none';
      if (show) visible++;
    }});
    counter.textContent = visible + ' dari ' + allRows.length + ' baris';
  }}
  search.addEventListener('input', applyFilter);
  prov.addEventListener('change', applyFilter);
  sifat.addEventListener('change', applyFilter);
  applyFilter();

  // Sort kolom on click
  Array.from(tbl.tHead.rows[0].cells).forEach((th, idx) => {{
    let asc = true;
    th.addEventListener('click', () => {{
      const sorted = allRows.slice().sort((a, b) => {{
        const av = a.cells[idx].textContent.trim();
        const bv = b.cells[idx].textContent.trim();
        const an = parseFloat(av), bn = parseFloat(bv);
        if (!isNaN(an) && !isNaN(bn)) return asc ? an - bn : bn - an;
        return asc ? av.localeCompare(bv, 'id') : bv.localeCompare(av, 'id');
      }});
      sorted.forEach(r => tbody.appendChild(r));
      asc = !asc;
    }});
  }});
}})();
</script>
</body></html>"""
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--input", type=Path, default=DEFAULT_KAB)
    parser.add_argument("--geojson", type=Path, default=DEFAULT_GEOJSON)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    print("=== BUILD DASHBOARD ===")
    with args.input.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(f"Input rows (kab×ZOM): {len(rows)}")

    kab_data = aggregate_per_kabupaten(rows)
    print(f"Unique kabupaten: {len(kab_data)}")

    geojson = json.loads(args.geojson.read_text(encoding="utf-8"))
    # Tambahkan property bps_kode (gabungan province_id+kabkot_id)
    for f in geojson["features"]:
        p = f["properties"]
        p["bps_kode"] = f"{p['province_id']}{p['kabkot_id']}"

    print("Building figures...")
    figs = {
        "map": build_choropleth(kab_data, geojson),
        "bar_prov": build_bar_per_provinsi(kab_data),
        "comparison": build_comparison(kab_data),
        "sifat": build_sifat_chart(kab_data),
    }

    table_html = build_table_html(kab_data)

    # Summary stats
    n_zom = len({z for r in rows for z in [r["zom"]]})
    sifat_count = Counter(r["sifat_musim"] for r in kab_data)
    perb_count = Counter()
    for r in kab_data:
        v = (r["perbandingan_awal_normal"] or "").upper()
        if "MAJU" in v:
            perb_count["MAJU"] += 1
        elif "MUNDUR" in v:
            perb_count["MUNDUR"] += 1
        elif v == "SAMA":
            perb_count["SAMA"] += 1
        elif "SUDAH" in v:
            perb_count["SUDAH"] += 1
    bulan_count = Counter(r["earliest_bulan"] for r in kab_data if r["earliest_bulan"] and r["earliest_bulan"] != "SUDAH MK")
    mode_bulan = bulan_count.most_common(1)[0][0] if bulan_count else "—"
    summary = {
        "n_kab": len(kab_data),
        "n_kab_total": 514,
        "n_zom": n_zom,
        "build_date": "Mei 2026",
        "n_kab_bn": sifat_count.get("BN", 0),
        "n_kab_maju": perb_count.get("MAJU", 0),
        "n_kab_mundur": perb_count.get("MUNDUR", 0),
        "n_kab_sudah_mk": perb_count.get("SUDAH", 0),
        "mode_bulan": BULAN_FULL.get(mode_bulan, mode_bulan),
        "provinsi_list": sorted({r["kab_provinsi_bps"].title() for r in kab_data}),
    }

    print("Rendering HTML...")
    page = render_html(figs, table_html, summary)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    size_mb = args.out.stat().st_size / 1024 / 1024
    print(f"\n[OK] {args.out}: {size_mb:.2f} MB")


if __name__ == "__main__":
    main()
