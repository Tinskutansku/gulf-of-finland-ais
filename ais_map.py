#!/usr/bin/env python3
"""
Draws an interactive map of AIS vessel positions at one moment in time,
for example the sensing time of a Sentinel-1 image.

Each vessel's position is estimated for that exact moment:
  * interpolated between the last report before and the first report after it, or
  * projected forward/backward with speed and course (dead reckoning) when only
    one side is available. Vessels whose nearest report is too far away are dropped.

The map can be filtered by ship type, destination country and flag state.

Usage:
    python ais_map.py 2026-12-08T04:33:30
    python ais_map.py 2026-12-08T04:33:30 --window 10 --data ais_data --out docs/index.html

The time is given in UTC, like the "Sensing time" in Copernicus Browser.
Requires Python 3.9 or newer. No third-party packages.
"""

import argparse
import csv
import glob
import gzip
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone

# The first three digits of an MMSI (the MID) identify the flag state.
MID = {}
for codes, country in [
    ("201", "Albania"), ("209 210 212", "Cyprus"), ("211 218", "Germany"),
    ("219 220", "Denmark"), ("224 225", "Spain"), ("226 227 228", "France"),
    ("215 229 248 249 256", "Malta"), ("230", "Finland"), ("231", "Faroe Islands"),
    ("232 233 234 235", "United Kingdom"), ("236", "Gibraltar"),
    ("237 239 240 241", "Greece"), ("244 245 246", "Netherlands"), ("247", "Italy"),
    ("250", "Ireland"), ("255", "Portugal (Madeira)"), ("257 258 259", "Norway"),
    ("261", "Poland"), ("265 266", "Sweden"), ("271", "Turkey"), ("273", "Russia"),
    ("275", "Latvia"), ("276", "Estonia"), ("277", "Lithuania"),
    ("304 305", "Antigua and Barbuda"), ("308 309 311", "Bahamas"), ("312", "Belize"),
    ("314", "Barbados"), ("316", "Canada"), ("338 366 367 368 369", "United States"),
    ("341", "Saint Kitts and Nevis"),
    ("351 352 353 354 355 356 357 370 371 372 373 374", "Panama"),
    ("375 376 377", "Saint Vincent and the Grenadines"), ("378", "British Virgin Islands"),
    ("412 413 414", "China"), ("416", "Taiwan"), ("419", "India"), ("422", "Iran"),
    ("431 432", "Japan"), ("440 441", "South Korea"), ("457", "Mongolia"),
    ("470 471", "United Arab Emirates"), ("477", "Hong Kong"), ("511", "Palau"),
    ("518", "Cook Islands"), ("525", "Indonesia"), ("533", "Malaysia"),
    ("538", "Marshall Islands"), ("548", "Philippines"),
    ("563 564 565 566", "Singapore"), ("572", "Tuvalu"), ("574", "Vietnam"),
    ("577", "Vanuatu"), ("613", "Cameroon"), ("616 620", "Comoros"),
    ("626", "Gabon"), ("636 637", "Liberia"), ("667", "Sierra Leone"),
    ("671", "Togo"), ("677", "Tanzania"),
]:
    for c in codes.split():
        MID[c] = country

# The destination is free text typed by the crew, so it is normalised.
LOCODES = {
    "RU": ("Russia", {"ULU": "Ust-Luga", "LED": "St Petersburg", "PRI": "Primorsk",
                      "VYS": "Vysotsk", "VYG": "Vyborg", "VBG": "Vyborg",
                      "BLT": "Baltiysk", "KGD": "Kaliningrad"}),
    "FI": ("Finland", {"HEL": "Helsinki", "KTK": "Kotka", "HMN": "Hamina",
                       "INK": "Inkoo", "SKV": "Porvoo (Sköldvik)", "PRV": "Porvoo",
                       "HKO": "Hanko", "TKU": "Turku", "LOV": "Loviisa"}),
    "EE": ("Estonia", {"TLL": "Tallinn", "MUG": "Muuga", "SLM": "Sillamäe",
                       "KND": "Kunda", "PLA": "Paldiski"}),
}
KEYWORDS = [
    ("USTLUGA", "Russia", "Ust-Luga"), ("PETERSBURG", "Russia", "St Petersburg"),
    ("STPETE", "Russia", "St Petersburg"), ("SPB", "Russia", "St Petersburg"),
    ("PRIMORSK", "Russia", "Primorsk"), ("VYSOTSK", "Russia", "Vysotsk"),
    ("VYBORG", "Russia", "Vyborg"), ("KALININGRAD", "Russia", "Kaliningrad"),
    ("MOSHCHN", "Russia", "Moshchny Island"),
    ("HELSINKI", "Finland", "Helsinki"), ("VUOSAARI", "Finland", "Helsinki"),
    ("KOTKA", "Finland", "Kotka"), ("HAMINA", "Finland", "Hamina"),
    ("PORVOO", "Finland", "Porvoo"), ("SKOLDVIK", "Finland", "Porvoo (Sköldvik)"),
    ("INKOO", "Finland", "Inkoo"), ("HANKO", "Finland", "Hanko"),
    ("TAMMISAARI", "Finland", "Tammisaari"),
    ("TALLIN", "Estonia", "Tallinn"), ("MUUGA", "Estonia", "Muuga"),
    ("SILLAM", "Estonia", "Sillamäe"), ("PALDISKI", "Estonia", "Paldiski"),
    ("KUNDA", "Estonia", "Kunda"), ("HUNDIPEA", "Estonia", "Tallinn"),
    ("PALJASSAARE", "Estonia", "Tallinn"), ("MEERUSE", "Estonia", "Tallinn"),
    ("LENNUSADAM", "Estonia", "Tallinn"),
]

KNOT_MS = 0.514444   # metres per second in one knot
EARTH_R = 6371000.0


def normalize_destination(raw):
    raw = (raw or "").strip()
    # "origin > destination" style: use the last part
    last = re.split(r">+", raw)[-1].strip() or raw
    s = re.sub(r"[^A-Z]", "", last.upper())
    if not s:
        return "Missing", ""
    if "FORORDER" in s or "TOORDER" in s:
        return "Not stated", "For orders"
    for key, country, port in KEYWORDS:
        if key in s:
            return country, port
    if len(s) >= 5 and s[:2] in LOCODES:
        country, ports = LOCODES[s[:2]]
        return country, ports.get(s[2:5], last)
    return "Other", last


def parse_time(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def ship_category(code):
    try:
        c = int(code)
    except (TypeError, ValueError):
        return "Unknown"
    if 60 <= c <= 69:
        return "Passenger"
    if 70 <= c <= 79:
        return "Cargo"
    if 80 <= c <= 89:
        return "Tanker"
    if c in (31, 32, 52):
        return "Tug"
    if c == 30:
        return "Fishing"
    if c in (36, 37):
        return "Pleasure craft"
    if c in (35, 55):
        return "Military / law enforcement"
    if c in (50, 51, 53, 54, 58):
        return "Pilot / SAR / other service"
    return "Other"


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def dead_reckon(lon, lat, sog_kn, cog_deg, seconds):
    """Moves a position along course and speed for the given time (seconds may be negative)."""
    if sog_kn is None or cog_deg is None or sog_kn >= 102.2 or cog_deg >= 360:
        return lon, lat, False          # 102.3 kn / 360° mean "not available" in AIS
    dist = sog_kn * KNOT_MS * seconds
    rad = math.radians(cog_deg)
    dlat = dist * math.cos(rad) / EARTH_R
    dlon = dist * math.sin(rad) / (EARTH_R * math.cos(math.radians(lat)))
    return lon + math.degrees(dlon), lat + math.degrees(dlat), True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("time", help="moment in UTC, e.g. 2026-12-08T04:33:30")
    ap.add_argument("--window", type=int, default=10,
                    help="how many minutes from the moment to look for reports (default 10)")
    ap.add_argument("--data", default="ais_data")
    ap.add_argument("--out", default=None, help="output HTML file (default map_<time>.html)")
    args = ap.parse_args()

    target = parse_time(args.time)
    win = timedelta(minutes=args.window)

    tracks = {}
    for f in sorted(glob.glob(os.path.join(args.data, "ais_*.csv.gz"))):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                t = parse_time(r["timestamp_utc"])
                if abs(t - target) > win:
                    continue
                lon, lat = to_float(r["lon"]), to_float(r["lat"])
                if lon is None or lat is None:
                    continue
                tracks.setdefault(r["mmsi"], []).append((t, lon, lat, r))

    vessels = {}
    for f in sorted(glob.glob(os.path.join(args.data, "vessels_*.csv.gz"))):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                vessels[r["mmsi"]] = r

    ships = []
    for mmsi, pts in tracks.items():
        pts.sort(key=lambda p: p[0])
        before = [p for p in pts if p[0] <= target]
        after = [p for p in pts if p[0] > target]
        if before and after:
            b, a = before[-1], after[0]
            k = (target - b[0]) / (a[0] - b[0])
            lon = b[1] + k * (a[1] - b[1])
            lat = b[2] + k * (a[2] - b[2])
            gap = min(target - b[0], a[0] - target)
            ref = b[3]
            method = "interpolated"
        else:
            p = before[-1] if before else after[0]
            ref = p[3]
            dt = (target - p[0]).total_seconds()
            lon, lat, moved = dead_reckon(p[1], p[2], to_float(ref.get("sog")), to_float(ref.get("cog")), dt)
            gap = abs(target - p[0])
            method = "dead reckoning" if moved else "nearest report"
        v = vessels.get(mmsi, {})
        a_, b_ = to_float(v.get("referencePointA")), to_float(v.get("referencePointB"))
        c_, d_ = to_float(v.get("referencePointC")), to_float(v.get("referencePointD"))
        length = a_ + b_ if a_ is not None and b_ is not None and a_ + b_ > 0 else None
        width = c_ + d_ if c_ is not None and d_ is not None and c_ + d_ > 0 else None
        dest_raw = (v.get("destination") or "").strip()
        dest_country, dest_port = normalize_destination(dest_raw)
        ships.append({
            "mmsi": mmsi,
            "name": (v.get("name") or "").strip() or "(no name)",
            "type": ship_category(v.get("shipType")),
            "typeCode": v.get("shipType"),
            "flag": MID.get(mmsi[:3], f"Unknown (MID {mmsi[:3]})"),
            "length": length,
            "width": width,
            "destRaw": dest_raw,
            "destCountry": dest_country,
            "destPort": dest_port,
            "sog": to_float(ref.get("sog")),
            "cog": to_float(ref.get("cog")),
            "lon": round(lon, 6),
            "lat": round(lat, 6),
            "gapSec": int(gap.total_seconds()),
            "method": method,
        })

    stamp = target.strftime("%Y-%m-%dT%H%M%S")
    out = args.out or f"map_{stamp}.html"
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    html = TEMPLATE.replace("__DATA__", json.dumps(ships, ensure_ascii=False)) \
                   .replace("__TIME__", target.strftime("%Y-%m-%d %H:%M:%S UTC"))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    methods = {}
    for s in ships:
        methods[s["method"]] = methods.get(s["method"], 0) + 1
    print(f"{len(ships)} vessels at {target:%Y-%m-%d %H:%M:%S} UTC ({methods}) -> {out}")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Gulf of Finland AIS __TIME__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
  html, body, #map { height: 100%; margin: 0; font-family: system-ui, sans-serif; }
  .panel { position: absolute; top: 10px; right: 10px; z-index: 1000; background: #fff;
           padding: 10px 14px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.25);
           font-size: 13px; width: 270px; max-height: calc(100% - 40px); overflow-y: auto; }
  .panel h1 { font-size: 15px; margin: 0 0 6px; }
  .panel h2 { font-size: 12px; color: #555; margin: 12px 0 4px; }
  .panel label { display: block; margin: 2px 0; cursor: pointer; }
  .panel select { width: 100%; padding: 4px; font-size: 13px; }
  .sw { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }
  .muted { color: #666; }
  .count { font-weight: 600; margin-top: 4px; }
  @media (max-width: 600px) { .panel { width: auto; left: 10px; max-height: 45%; } }
</style>
</head>
<body>
<div id="map"></div>
<div class="panel">
  <h1>AIS vessels __TIME__</h1>
  <div class="muted">Circle size shows length, the line shows heading.</div>
  <div class="count" id="count"></div>

  <h2>Destination country</h2>
  <select id="dest"></select>

  <h2>Flag state</h2>
  <select id="flag"></select>

  <h2>Ship type</h2>
  <div id="legend"></div>

  <h2>Background</h2>
  <label><input type="checkbox" id="dark" checked> Dark map</label>
</div>
<script>
const ships = __DATA__;
const colors = {
  "Passenger": "#2f7bff", "Cargo": "#2fbf71", "Tanker": "#ff8a00",
  "Tug": "#b05cff", "Fishing": "#00bcd4", "Pleasure craft": "#ff4fa3",
  "Military / law enforcement": "#e53935", "Pilot / SAR / other service": "#ffd400",
  "Other": "#9e9e9e", "Unknown": "#cccccc"
};
const map = L.map("map").setView([59.95, 25.0], 9);
const light = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
  { maxZoom: 16, attribution: "Tiles &copy; Esri" });
const dark = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
  { maxZoom: 16, attribution: "Tiles &copy; Esri" });
dark.addTo(map);
map.attributionControl.addAttribution("AIS: Fintraffic / digitraffic.fi, CC 4.0 BY");
document.getElementById("dark").addEventListener("change", e => {
  if (e.target.checked) { map.removeLayer(light); dark.addTo(map); }
  else { map.removeLayer(dark); light.addTo(map); }
});

const fmt = (v, d = 0, u = "") => v == null ? "–" : v.toFixed(d) + u;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

// One layerGroup per vessel (circle + heading line)
for (const s of ships) {
  const c = colors[s.type] || "#999";
  const r = s.length ? Math.max(4, Math.min(12, s.length / 20)) : 4;
  const g = L.layerGroup();
  const m = L.circleMarker([s.lat, s.lon], { radius: r, color: c, fillColor: c, fillOpacity: .8, weight: 1 });
  if (s.cog != null && s.sog != null && s.sog > 0.5 && s.cog < 360) {
    const rad = s.cog * Math.PI / 180, len = 0.004 + s.sog * 0.0015;
    const end = [s.lat + Math.cos(rad) * len, s.lon + Math.sin(rad) * len / Math.cos(s.lat * Math.PI / 180)];
    g.addLayer(L.polyline([[s.lat, s.lon], end], { color: c, weight: 2 }));
  }
  const dest = s.destPort ? `${esc(s.destPort)} (${esc(s.destCountry)})` : esc(s.destCountry);
  m.bindPopup(`<b>${esc(s.name)}</b><br>${esc(s.type)} (code ${esc(s.typeCode) || "–"})<br>
    Flag <b>${esc(s.flag)}</b><br>
    Destination <b>${dest}</b>${s.destRaw && s.destRaw !== s.destPort ? ` <span class="muted">(AIS: "${esc(s.destRaw)}")</span>` : ""}<br>
    Length ${fmt(s.length, 0, " m")}, beam ${fmt(s.width, 0, " m")}<br>
    Speed ${fmt(s.sog, 1, " kn")}, course ${fmt(s.cog, 0, "°")}<br>
    MMSI ${esc(s.mmsi)}<br>
    <span class="muted">${esc(s.method)}, nearest AIS report ${s.gapSec} s away</span>`);
  g.addLayer(m);
  s.layer = g;
}

// Filters
function fillSelect(id, key, order) {
  const counts = {};
  ships.forEach(s => counts[s[key]] = (counts[s[key]] || 0) + 1);
  const keys = Object.keys(counts).sort(order || ((a, b) => counts[b] - counts[a]));
  const sel = document.getElementById(id);
  sel.innerHTML = `<option value="">All (${ships.length})</option>` +
    keys.map(k => `<option value="${esc(k)}">${esc(k)} (${counts[k]})</option>`).join("");
  sel.addEventListener("change", apply);
}
const destOrder = ["Russia", "Finland", "Estonia", "Other", "Not stated", "Missing"];
fillSelect("dest", "destCountry", (a, b) => destOrder.indexOf(a) - destOrder.indexOf(b));
fillSelect("flag", "flag");

const typeOn = {};
const legend = document.getElementById("legend");
Object.keys(colors).filter(k => ships.some(s => s.type === k)).forEach(k => {
  typeOn[k] = true;
  const n = ships.filter(s => s.type === k).length;
  const lab = document.createElement("label");
  lab.innerHTML = `<input type="checkbox" checked> <span class="sw" style="background:${colors[k]}"></span>${k} (${n})`;
  lab.querySelector("input").addEventListener("change", e => { typeOn[k] = e.target.checked; apply(); });
  legend.appendChild(lab);
});

function apply() {
  const d = document.getElementById("dest").value, f = document.getElementById("flag").value;
  let shown = 0;
  for (const s of ships) {
    const ok = typeOn[s.type] && (!d || s.destCountry === d) && (!f || s.flag === f);
    if (ok) { s.layer.addTo(map); shown++; } else map.removeLayer(s.layer);
  }
  document.getElementById("count").textContent = `Showing ${shown} of ${ships.length} vessels`;
}
apply();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
