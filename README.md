# Gulf of Finland ship traffic from open data

A small open-data project that collects live AIS ship positions from the Gulf of Finland and draws them on an interactive map. The next step is to compare them with Sentinel-1 radar satellite images and find ships that show up on radar but not in AIS.

**[Open the live map →](https://tinskutansku.github.io/gulf-of-finland-ais/)**

![AIS ships in the Gulf of Finland on 8 December 2026 at 04:33 UTC](docs/ais-map.png)

*Ships in the gulf at the moment of a Sentinel-1 overpass. Colour shows the ship type, circle size the length and the line the heading. The map can be filtered by destination country, flag state and ship type.*

## Why I built this

I wanted to find out whether working with satellite and SAR data is something I would enjoy, so I tried it hands-on with free, public data. It turned out to feel a lot like detective work. Every dot raises a question about what the ship is, where it is going and why it is sitting still.

## What it does

- **`ais_collector.py`** polls the [Digitraffic](https://www.digitraffic.fi/en/marine-traffic/) open AIS API every minute, keeps the ships inside the Gulf of Finland and saves them to daily gzip CSV files. Ship details such as name, type and dimensions are fetched once a day. Digitraffic keeps no position history, so the collector builds its own.
- **`ais_map.py`** takes a moment in time (for example a satellite image's sensing time) and estimates every ship's position at that exact second. When there are reports on both sides of the moment, it interpolates between them. When there is only one, it projects the position forward or backward with the ship's speed and course (dead reckoning). The result is an interactive Leaflet map where ships can be filtered by type, destination country and flag state.

Both scripts use only the Python standard library.

## What I learned from the first night of data

About 12 hours of collection on 7–8 December 2026 showed the following.

- **399 different ships** moved in the gulf, 158 of them cargo ships and 78 tankers.
- About **40 % of cargo ships and tankers** were heading to a Russian port, most often Ust-Luga and St Petersburg. At the moment of the satellite overpass, 22 cargo ships and tankers sat still in the open gulf between Porvoo and the Estonian coast, far from any port. Half of them were heading for Russian ports and most of the rest stated no destination at all ("FOR ORDERS"). Why they wait there is the kind of question I would want a product to help answer.
- **The destination field is free text** typed by the crew. Tallinn alone appeared under four different harbour names, and some ships wrote their whole route ("NL RTM > FI SKV"). Fifteen ships only said "FOR ORDERS". The map script normalises these into ports and countries.
- **Flags of convenience are everywhere.** Liberia, Panama, the Marshall Islands and Madeira were among the most common flags. The flag tells where a ship is registered, not who owns it.
- **Open AIS is not the whole picture.** Digitraffic publishes Class A position and metadata messages only and filters out all fishing vessels ([Digitraffic AIS](https://www.digitraffic.fi/en/marine-traffic/ais)). Class B transmitters, typical for leisure boats and smaller vessels, are therefore missing. Fintraffic's own privacy policy lists the AIS data of Class B leisure vessels as personal data ([Fintraffic VTS privacy policy](https://www.fintraffic.fi/en/vts/privacy-policy)), which is the likely reason they are not shared openly. On a radar image all of these vessels would look like ships without AIS.

## Next steps

1. Match the AIS positions with a Sentinel-1 image taken while the collector was running.
2. Detect ships in the radar image automatically, starting from the Copernicus [ship detection and AIS identification notebook](https://documentation.dataspace.copernicus.eu/notebook-samples/sentinelhub/data_integration/ship_detection_and_ais_identification.html).
3. Match radar detections to AIS within a distance tolerance. A moving ship can appear shifted in a SAR image along the satellite's flight direction (the azimuth shift caused by its own motion), so the two positions will rarely sit exactly on top of each other.
4. Mark radar detections that have no AIS match.
5. Write a one-page product note on the main challenges.

The product questions I find most interesting are **false alarms** and **revisit time**. Not every radar dot without AIS is suspicious, since small boats, islets, wind turbines and, in winter, sea ice can all look like ships. An analyst drowns in alerts unless the product filters them. Sentinel-1 also covers the same spot only every few days. In the first week of December this part of the gulf was imaged on the 1st, 2nd and 7th, while someone monitoring a shipping lane needs answers within hours.

## Usage

Requires Python 3.9 or newer. No packages to install.

```
python ais_collector.py                                      # collect into ./ais_data, stop with Ctrl+C
python ais_map.py 2026-12-08T04:33:30                        # map for a moment in UTC
python ais_map.py 2026-12-08T04:33:30 --out docs/index.html  # update the live demo
```

On Windows `py` works in place of `python`. The map file opens in any browser.

## Data and licences

- AIS data – Fintraffic / [digitraffic.fi](https://www.digitraffic.fi/), licence CC 4.0 BY
- Radar images – Copernicus Sentinel-1, via the [Copernicus Data Space Ecosystem](https://dataspace.copernicus.eu/)
- Map tiles – Esri
- Code – MIT licence, see [LICENSE](LICENSE)
