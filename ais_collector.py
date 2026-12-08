#!/usr/bin/env python3
"""
AIS collector for the Gulf of Finland (Digitraffic open data).

Polls the positions of all vessels once a minute, keeps those inside the
Gulf of Finland and appends them to daily gzip CSV files. Vessel metadata
(name, type, dimensions) is fetched separately once a day.

Uses only the Python standard library (Python 3.9+), so it also runs as is
on a Raspberry Pi.

Usage:
    python ais_collector.py                 # saves into ./ais_data
    python ais_collector.py --out /path     # custom folder
    python ais_collector.py --interval 30   # poll every 30 s

Stop with Ctrl+C. For long runs on Linux, for example:
    nohup python3 ais_collector.py > ais.log 2>&1 &
"""

import argparse
import csv
import gzip
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

LOCATIONS_URL = "https://meri.digitraffic.fi/api/ais/v1/locations"
VESSELS_URL = "https://meri.digitraffic.fi/api/ais/v1/vessels"

# Digitraffic asks clients to identify themselves with this header.
USER_AGENT = "TanjaLilja/ais-sar-demo"

# Roughly the Gulf of Finland from Hanko to St Petersburg (lon_min, lat_min, lon_max, lat_max)
BBOX = (22.5, 59.2, 30.4, 60.8)

LOCATION_FIELDS = [
    "mmsi", "lon", "lat", "sog", "cog", "heading", "navStat",
    "rot", "posAcc", "timestamp_utc", "fetched_utc",
]
VESSEL_FIELDS = [
    "mmsi", "name", "shipType", "callSign", "imo", "destination",
    "draught", "referencePointA", "referencePointB",
    "referencePointC", "referencePointD", "fetched_utc",
]

running = True


def stop(signum, frame):
    global running
    running = False
    print("\nStopping...", flush=True)


def fetch_json(url, timeout=30):
    req = urllib.request.Request(url, headers={
        "Digitraffic-User": USER_AGENT,
        "Accept-Encoding": "gzip",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return json.loads(raw)


def in_bbox(lon, lat):
    return BBOX[0] <= lon <= BBOX[2] and BBOX[1] <= lat <= BBOX[3]


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="seconds")


def append_rows(path, fields, rows):
    new_file = not os.path.exists(path)
    with gzip.open(path, "at", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new_file:
            w.writeheader()
        w.writerows(rows)


def collect_locations(out_dir, seen):
    data = fetch_json(LOCATIONS_URL)
    now = datetime.now(timezone.utc)
    rows = []
    for feat in data.get("features", []):
        try:
            lon, lat = feat["geometry"]["coordinates"][:2]
        except (KeyError, TypeError, ValueError):
            continue
        if not in_bbox(lon, lat):
            continue
        p = feat.get("properties", {})
        mmsi = feat.get("mmsi", p.get("mmsi"))
        ts = p.get("timestampExternal")
        if mmsi is None or ts is None:
            continue
        key = (mmsi, ts)
        if key in seen:          # this position report is already saved
            continue
        seen.add(key)
        rows.append({
            "mmsi": mmsi, "lon": lon, "lat": lat,
            "sog": p.get("sog"), "cog": p.get("cog"),
            "heading": p.get("heading"), "navStat": p.get("navStat"),
            "rot": p.get("rot"), "posAcc": p.get("posAcc"),
            "timestamp_utc": iso(ts),
            "fetched_utc": now.isoformat(timespec="seconds"),
        })
    if rows:
        path = os.path.join(out_dir, f"ais_{now:%Y-%m-%d}.csv.gz")
        append_rows(path, LOCATION_FIELDS, rows)
    return len(rows)


def collect_vessels(out_dir):
    data = fetch_json(VESSELS_URL, timeout=60)
    now = datetime.now(timezone.utc)
    rows = [{k: v.get(k) for k in VESSEL_FIELDS[:-1]} | {"fetched_utc": now.isoformat(timespec="seconds")}
            for v in data]
    path = os.path.join(out_dir, f"vessels_{now:%Y-%m-%d}.csv.gz")
    append_rows(path, VESSEL_FIELDS, rows)
    return len(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="ais_data")
    ap.add_argument("--interval", type=int, default=60, help="polling interval in seconds (default 60)")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    seen = set()
    last_vessels_day = None
    backoff = args.interval

    print(f"Collecting AIS data for area {BBOX} into {args.out}", flush=True)
    while running:
        started = time.time()
        today = datetime.now(timezone.utc).date()
        try:
            if today != last_vessels_day:
                n = collect_vessels(args.out)
                last_vessels_day = today
                seen.clear()     # keep memory use bounded
                print(f"{datetime.now():%H:%M:%S} vessel metadata: {n}", flush=True)
            n = collect_locations(args.out, seen)
            print(f"{datetime.now():%H:%M:%S} new positions: {n}", flush=True)
            backoff = args.interval
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
            backoff = min(backoff * 2, 600)
            print(f"{datetime.now():%H:%M:%S} error: {e} (retrying in {backoff} s)",
                  file=sys.stderr, flush=True)
        wait = backoff - (time.time() - started)
        while running and wait > 0:
            time.sleep(min(wait, 1))
            wait -= 1
    print("Done.")


if __name__ == "__main__":
    main()
