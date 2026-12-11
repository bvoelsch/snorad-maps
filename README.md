# snorad-maps

Prebuilt ski-resort trail and lift data for the Snorad Android app (an offline
snowboard tracker), so the app does not depend on the public Overpass API at
download time.

Each resort file is the **raw Overpass JSON** (gzip) of the same per-resort pack
query the app uses (`OverpassQueries.resortPack`), so the app's converter is
reused unchanged. A GitHub Action rebuilds everything weekly (Mondays 09:00 UTC)
and publishes to the `packs` release.

## Download URLs

- Index: `https://github.com/bvoelsch/snorad-maps/releases/download/packs/index.json`
- Resort pack: `https://github.com/bvoelsch/snorad-maps/releases/download/packs/<file>`
  (`file` comes from the index, e.g. `osm-way-461239598.overpass.json.gz`)

`index.json` lists each resort's id, name, bbox, centroid, file, byte size,
sha256 of the gz file, and the OSM data timestamp.

## Adding a resort

Colorado resorts (`landuse=winter_sports` with a name) are discovered automatically.
For others, add the OSM id (`osm-way-N` or `osm-relation-N`) to `extra-resorts.txt`,
one per line (`#` comments allowed), and run the workflow.

## Building locally

    python3 build.py --only osm-way-461239598   # Arapahoe Basin
    python3 build.py --dry-run
    python3 -m unittest

## Licence

Code: MIT (`LICENSE`).

Data: Contains data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
available under the [ODbL](https://opendatacommons.org/licenses/odbl/1-0/).
The published data files are ODbL as well; see `LICENSE-DATA`.
