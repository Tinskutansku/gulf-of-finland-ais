#!/usr/bin/env python3
"""
Tekee kartan AIS-alusten sijainneista tietyllä hetkellä (esim. Sentinel-1-kuvan
kuvaushetkellä). Jokaisen aluksen sijainti interpoloidaan lähimpien ennen ja
jälkeen tulleiden sijaintien välistä.

Kartalla voi suodattaa alustyypin, määränpäämaan ja lippuvaltion mukaan.

Käyttö:
    py ais_kartta.py 2026-12-08T04:33:30
    py ais_kartta.py 2026-12-08T04:33:30 --ikkuna 10 --data ais_data

Aika annetaan UTC-aikana, kuten Copernicus Browserin "Sensing time".
Tulos: kartta_<aika>.html samaan kansioon. Avaa se selaimessa.
"""

import argparse
import csv
import glob
import gzip
import json
import os
import re
from datetime import datetime, timedelta, timezone

# MMSI-tunnuksen kolme ensimmäistä numeroa (MID) kertovat lippuvaltion.
MID = {}
for codes, country in [
    ("201", "Albania"), ("209 210 212", "Kypros"), ("211 218", "Saksa"),
    ("219 220", "Tanska"), ("224 225", "Espanja"), ("226 227 228", "Ranska"),
    ("215 229 248 249 256", "Malta"), ("230", "Suomi"), ("231", "Färsaaret"),
    ("232 233 234 235", "Iso-Britannia"), ("236", "Gibraltar"),
    ("237 239 240 241", "Kreikka"), ("244 245 246", "Alankomaat"), ("247", "Italia"),
    ("250", "Irlanti"), ("255", "Portugali (Madeira)"), ("257 258 259", "Norja"),
    ("261", "Puola"), ("265 266", "Ruotsi"), ("271", "Turkki"), ("273", "Venäjä"),
    ("275", "Latvia"), ("276", "Viro"), ("277", "Liettua"),
    ("304 305", "Antigua ja Barbuda"), ("308 309 311", "Bahama"), ("312", "Belize"),
    ("314", "Barbados"), ("316", "Kanada"), ("338 366 367 368 369", "Yhdysvallat"),
    ("341", "Saint Kitts ja Nevis"),
    ("351 352 353 354 355 356 357 370 371 372 373 374", "Panama"),
    ("375 376 377", "Saint Vincent ja Grenadiinit"), ("378", "Brittiläiset Neitsytsaaret"),
    ("412 413 414", "Kiina"), ("416", "Taiwan"), ("419", "Intia"), ("422", "Iran"),
    ("431 432", "Japani"), ("440 441", "Etelä-Korea"), ("457", "Mongolia"),
    ("470 471", "Arabiemiirikunnat"), ("477", "Hongkong"), ("511", "Palau"),
    ("518", "Cookinsaaret"), ("525", "Indonesia"), ("533", "Malesia"),
    ("538", "Marshallinsaaret"), ("548", "Filippiinit"),
    ("563 564 565 566", "Singapore"), ("572", "Tuvalu"), ("574", "Vietnam"),
    ("577", "Vanuatu"), ("613", "Kamerun"), ("616 620", "Komorit"),
    ("626", "Gabon"), ("636 637", "Liberia"), ("667", "Sierra Leone"),
    ("671", "Togo"), ("677", "Tansania"),
]:
    for c in codes.split():
        MID[c] = country

# Määränpää on miehistön vapaasti kirjoittamaa tekstiä, joten se yhtenäistetään.
LOCODES = {
    "RU": ("Venäjä", {"ULU": "Ust-Luga", "LED": "Pietari", "PRI": "Primorsk",
                      "VYS": "Vysotsk", "VYG": "Viipuri", "VBG": "Viipuri", "BLT": "Baltijsk", "KGD": "Kaliningrad"}),
    "FI": ("Suomi", {"HEL": "Helsinki", "KTK": "Kotka", "HMN": "Hamina",
                     "INK": "Inkoo", "SKV": "Porvoo (Sköldvik)", "PRV": "Porvoo",
                     "HKO": "Hanko", "TKU": "Turku", "LOV": "Loviisa"}),
    "EE": ("Viro", {"TLL": "Tallinna", "MUG": "Muuga", "SLM": "Sillamäe",
                    "KND": "Kunda", "PLA": "Paldiski"}),
}
KEYWORDS = [
    ("USTLUGA", "Venäjä", "Ust-Luga"), ("PETERSBURG", "Venäjä", "Pietari"),
    ("STPETE", "Venäjä", "Pietari"), ("SPB", "Venäjä", "Pietari"),
    ("PRIMORSK", "Venäjä", "Primorsk"), ("VYSOTSK", "Venäjä", "Vysotsk"),
    ("VYBORG", "Venäjä", "Viipuri"), ("KALININGRAD", "Venäjä", "Kaliningrad"),
    ("HELSINKI", "Suomi", "Helsinki"), ("VUOSAARI", "Suomi", "Helsinki"),
    ("KOTKA", "Suomi", "Kotka"), ("HAMINA", "Suomi", "Hamina"),
    ("PORVOO", "Suomi", "Porvoo"), ("SKOLDVIK", "Suomi", "Porvoo (Sköldvik)"),
    ("INKOO", "Suomi", "Inkoo"), ("HANKO", "Suomi", "Hanko"),
    ("TALLIN", "Viro", "Tallinna"), ("MUUGA", "Viro", "Muuga"),
    ("SILLAM", "Viro", "Sillamäe"), ("PALDISKI", "Viro", "Paldiski"),
    ("KUNDA", "Viro", "Kunda"), ("HUNDIPEA", "Viro", "Tallinna"),
    ("PALJASSAARE", "Viro", "Tallinna"), ("MEERUSE", "Viro", "Tallinna"),
    ("LENNUSADAM", "Viro", "Tallinna"), ("MOSHCHN", "Venäjä", "Moštšnyi (Lavansaari)"),
    ("TAMMISAARI", "Suomi", "Tammisaari"),
]


def normalize_destination(raw):
    raw = (raw or "").strip()
    # Muoto "lähtö > määränpää": käytetään viimeistä osaa
    last = re.split(r">+", raw)[-1].strip() or raw
    s = re.sub(r"[^A-Z]", "", last.upper())
    if not s:
        return "Puuttuu", ""
    if "FORORDER" in s:
        return "Ei kerrottu", "For orders"
    for key, country, port in KEYWORDS:
        if key in s:
            return country, port
    if len(s) >= 5 and s[:2] in LOCODES:
        country, ports = LOCODES[s[:2]]
        return country, ports.get(s[2:5], last)
    return "Muu", last


def parse_time(s):
    s = s.replace("Z", "+00:00")
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t


def ship_category(code):
    try:
        c = int(code)
    except (TypeError, ValueError):
        return "Tuntematon"
    if 60 <= c <= 69:
        return "Matkustaja-alus"
    if 70 <= c <= 79:
        return "Rahtialus"
    if 80 <= c <= 89:
        return "Säiliöalus"
    if c in (31, 32, 52):
        return "Hinaaja"
    if c == 30:
        return "Kalastusalus"
    if c in (36, 37):
        return "Huvivene"
    if c in (35, 55):
        return "Viranomainen/sotilas"
    if c in (50, 51, 53, 54, 58):
        return "Luotsi/pelastus/muu palvelu"
    return "Muu"


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("aika", help="kuvaushetki UTC, esim. 2026-12-08T04:33:30")
    ap.add_argument("--ikkuna", type=int, default=10, help="kuinka monen minuutin päähän sijaintia etsitään (oletus 10)")
    ap.add_argument("--data", default="ais_data")
    ap.add_argument("--ulos", default=None)
    args = ap.parse_args()

    target = parse_time(args.aika)
    win = timedelta(minutes=args.ikkuna)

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
            method = "interpoloitu"
        else:
            p = before[-1] if before else after[0]
            lon, lat = p[1], p[2]
            gap = abs(target - p[0])
            ref = p[3]
            method = "lähin havainto"
        v = vessels.get(mmsi, {})
        a_, b_ = to_float(v.get("referencePointA")), to_float(v.get("referencePointB"))
        c_, d_ = to_float(v.get("referencePointC")), to_float(v.get("referencePointD"))
        length = a_ + b_ if a_ is not None and b_ is not None and a_ + b_ > 0 else None
        width = c_ + d_ if c_ is not None and d_ is not None and c_ + d_ > 0 else None
        dest_raw = (v.get("destination") or "").strip()
        dest_country, dest_port = normalize_destination(dest_raw)
        ships.append({
            "mmsi": mmsi,
            "name": (v.get("name") or "").strip() or "(nimi puuttuu)",
            "type": ship_category(v.get("shipType")),
            "typeCode": v.get("shipType"),
            "flag": MID.get(mmsi[:3], f"Tuntematon (MID {mmsi[:3]})"),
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
    out = args.ulos or f"kartta_{stamp}.html"
    html = TEMPLATE.replace("__DATA__", json.dumps(ships, ensure_ascii=False)) \
                   .replace("__TIME__", target.strftime("%Y-%m-%d %H:%M:%S UTC"))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"{len(ships)} alusta hetkellä {target:%Y-%m-%d %H:%M:%S} UTC -> {out}")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="fi">
<head>
<meta charset="utf-8">
<title>AIS __TIME__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
  html, body, #map { height: 100%; margin: 0; font-family: system-ui, sans-serif; }
  .panel { position: absolute; top: 10px; right: 10px; z-index: 1000; background: #fff;
           padding: 10px 14px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.25);
           font-size: 13px; width: 270px; max-height: calc(100% - 40px); overflow-y: auto; }
  .panel h1 { font-size: 15px; margin: 0 0 6px; }
  .panel h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: #555; margin: 12px 0 4px; }
  .panel label { display: block; margin: 2px 0; cursor: pointer; }
  .panel select { width: 100%; padding: 4px; font-size: 13px; }
  .sw { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }
  .muted { color: #666; }
  .count { font-weight: 600; margin-top: 4px; }
</style>
</head>
<body>
<div id="map"></div>
<div class="panel">
  <h1>AIS-alukset __TIME__</h1>
  <div class="muted">Pallon koko kertoo pituuden, viiva kulkusuunnan.</div>
  <div class="count" id="count"></div>

  <h2>Määränpäämaa</h2>
  <select id="dest"></select>

  <h2>Lippuvaltio</h2>
  <select id="flag"></select>

  <h2>Alustyyppi</h2>
  <div id="legend"></div>

  <h2>Tausta</h2>
  <label><input type="checkbox" id="dark" checked> Tumma tausta</label>
</div>
<script>
const ships = __DATA__;
const colors = {
  "Matkustaja-alus": "#2f7bff", "Rahtialus": "#2fbf71", "Säiliöalus": "#ff8a00",
  "Hinaaja": "#b05cff", "Kalastusalus": "#00bcd4", "Huvivene": "#ff4fa3",
  "Viranomainen/sotilas": "#e53935", "Luotsi/pelastus/muu palvelu": "#ffd400",
  "Muu": "#9e9e9e", "Tuntematon": "#cccccc"
};
const map = L.map("map").setView([59.95, 25.0], 9);
const light = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
  { maxZoom: 16, attribution: "Tiles &copy; Esri" });
const dark = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
  { maxZoom: 16, attribution: "Tiles &copy; Esri" });
dark.addTo(map);
document.getElementById("dark").addEventListener("change", e => {
  if (e.target.checked) { map.removeLayer(light); dark.addTo(map); }
  else { map.removeLayer(dark); light.addTo(map); }
});

const fmt = (v, d = 0, u = "") => v == null ? "–" : v.toFixed(d) + u;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

// Yksi layerGroup per alus (pallo + suuntaviiva)
for (const s of ships) {
  const c = colors[s.type] || "#999";
  const r = s.length ? Math.max(4, Math.min(12, s.length / 20)) : 4;
  const g = L.layerGroup();
  const m = L.circleMarker([s.lat, s.lon], { radius: r, color: c, fillColor: c, fillOpacity: .8, weight: 1 });
  if (s.cog != null && s.sog != null && s.sog > 0.5) {
    const rad = s.cog * Math.PI / 180, len = 0.004 + s.sog * 0.0015;
    const end = [s.lat + Math.cos(rad) * len, s.lon + Math.sin(rad) * len / Math.cos(s.lat * Math.PI / 180)];
    g.addLayer(L.polyline([[s.lat, s.lon], end], { color: c, weight: 2 }));
  }
  const dest = s.destPort ? `${esc(s.destPort)} (${esc(s.destCountry)})` : esc(s.destCountry);
  m.bindPopup(`<b>${esc(s.name)}</b><br>${esc(s.type)} (koodi ${esc(s.typeCode) || "–"})<br>
    Lippuvaltio <b>${esc(s.flag)}</b><br>
    Määränpää <b>${dest}</b>${s.destRaw && s.destRaw !== s.destPort ? ` <span class="muted">(AIS: "${esc(s.destRaw)}")</span>` : ""}<br>
    Pituus ${fmt(s.length, 0, " m")}, leveys ${fmt(s.width, 0, " m")}<br>
    Nopeus ${fmt(s.sog, 1, " kn")}, kurssi ${fmt(s.cog, 0, "°")}<br>
    MMSI ${esc(s.mmsi)}<br>
    <span class="muted">${s.method}, lähin AIS-viesti ${s.gapSec} s päässä</span>`);
  g.addLayer(m);
  s.layer = g;
}

// Suodattimet
function fillSelect(id, key, order) {
  const counts = {};
  ships.forEach(s => counts[s[key]] = (counts[s[key]] || 0) + 1);
  const keys = Object.keys(counts).sort(order || ((a, b) => counts[b] - counts[a]));
  const sel = document.getElementById(id);
  sel.innerHTML = `<option value="">Kaikki (${ships.length})</option>` +
    keys.map(k => `<option value="${esc(k)}">${esc(k)} (${counts[k]})</option>`).join("");
  sel.addEventListener("change", apply);
}
const destOrder = ["Venäjä", "Suomi", "Viro", "Muu", "Ei kerrottu", "Puuttuu"];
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
  document.getElementById("count").textContent = `Näkyvissä ${shown} / ${ships.length} alusta`;
}
apply();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
