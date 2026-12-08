# Gulf of Finland ship traffic from open data

A small open-data project that collects live AIS ship positions from the Gulf of Finland and draws them on an interactive map. The next step is to compare them with Sentinel-1 radar satellite images and find ships that show up on radar but not in AIS.

![AIS ships in the Gulf of Finland on 8 December 2026 at 04:33 UTC](docs/ais-map.png)

*282 ships at the moment of a Sentinel-1 overpass. Colour shows the ship type, circle size the length and the line the heading.*

## Why I built this

I wanted to find out whether working with satellite and SAR data is something I would enjoy, so I tried it hands-on with free, public data. It turned out to feel a lot like detective work. Every dot raises a question about what the ship is, where it is going and why it is sitting still.

## What it does

- **`ais_collector.py`** polls the [Digitraffic](https://www.digitraffic.fi/en/marine-traffic/) open AIS API every minute, keeps the ships inside the Gulf of Finland and saves them to daily gzip CSV files. Ship details such as name, type and dimensions are fetched once a day. Digitraffic keeps no history, so the collector builds its own.
- **`ais_kartta.py`** takes a moment in time (for example a satellite image's sensing time) and interpolates every ship's position to that exact second. It then writes an interactive Leaflet map where ships can be filtered by type, destination country and flag state.

Both scripts use only the Python standard library.

## What I learned from the first night of data

About 12 hours of collection on 7–8 December 2026 showed the following.

- **399 different ships** moved in the gulf, 158 of them cargo ships and 78 tankers.
- About **40 % of cargo ships and tankers** were heading to a Russian port, most often Ust-Luga and St Petersburg. A cluster of stationary cargo ships and tankers in the eastern gulf looks like an anchorage queue.
- **The destination field is free text** typed by the crew. Tallinn alone appeared under four different harbour names, and some ships wrote their whole route ("NL RTM > FI SKV"). Fifteen ships only said "FOR ORDERS". The map script normalises these into ports and countries.
- **Flags of convenience are everywhere.** Liberia, Panama, the Marshall Islands and Madeira were among the most common flags. The flag tells where a ship is registered, not who owns it.
- **Open AIS is not the whole picture.** Digitraffic publishes Class A messages, so smaller vessels with Class B transponders are missing entirely. On a radar image they would look like ships without AIS.

## Next steps

1. Match the AIS positions with a Sentinel-1 image taken while the collector was running.
2. Detect ships in the radar image automatically, starting from the Copernicus [ship detection and AIS identification notebook](https://documentation.dataspace.copernicus.eu/notebook-samples/sentinelhub/data_integration/ship_detection_and_ais_identification.html).
3. Mark radar detections that have no AIS match.
4. Write a one-page product note on the main challenges.

The product questions I find most interesting are **false alarms** and **revisit time**. Not every radar dot without AIS is suspicious, since small boats, islets, wind turbines and, in winter, sea ice can all look like ships. An analyst drowns in alerts unless the product filters them. Sentinel-1 also covers the same spot only every few days. In the first week of December this part of the gulf was imaged on the 1st, 2nd and 7th, while someone monitoring a shipping lane needs answers within hours.

## Usage

```
python ais_collector.py                       # collect into ./ais_data, stop with Ctrl+C
python ais_kartta.py 2026-12-08T04:33:30      # map for a moment in UTC
```

On Windows `py` works in place of `python`. The map file opens in any browser.

## Data and licences

- AIS data – Fintraffic / [digitraffic.fi](https://www.digitraffic.fi/), licence CC 4.0 BY
- Radar images – Copernicus Sentinel-1, via the [Copernicus Data Space Ecosystem](https://dataspace.copernicus.eu/)
- Map tiles – Esri
