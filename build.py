#!/usr/bin/env python3
"""Build prebuilt Overpass packs for ski resorts (Snorad app). Python 3.12, stdlib only."""
import argparse
import gzip
import hashlib
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
ENDPOINTS = ["https://overpass-api.de/api/interpreter",
             "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
             "https://overpass.private.coffee/api/interpreter"]
USER_AGENT = "snorad-maps-builder (+https://github.com/bvoelsch/snorad-maps)"
RELEASE_URL = "https://github.com/bvoelsch/snorad-maps/releases/download/packs/"
BACKOFFS = [30, 60, 120]
_preferred = 0  # index into ENDPOINTS of the last server that answered
SLEEP_BETWEEN = 5
METERS_PER_DEG_LAT = 111_320.0
OSM_ID = re.compile(r"^osm-(way|relation)-(\d+)$")

INDEX_QUERY = ('[out:json][timeout:120];area["ISO3166-2"="US-CO"]->.a;('
               'way(area.a)["landuse"="winter_sports"]["name"];'
               'relation(area.a)["landuse"="winter_sports"]["name"];'
               ');out tags bb;')


def fmt(d: float) -> str:
    return f"{d:.5f}"


def expand_bbox(south, west, north, east, meters=1000.0):
    """Replicates core BBox.expandedByMeters."""
    d_lat = meters / METERS_PER_DEG_LAT
    worst = min(89.0, max(abs(south), abs(north)))
    d_lon = d_lat / math.cos(worst / 180.0 * math.pi)
    return (max(-90.0, south - d_lat), max(-180.0, west - d_lon),
            min(90.0, north + d_lat), min(180.0, east + d_lon))


def pack_query(south, west, north, east, resort_id=None) -> str:
    """Identical to OverpassQueries.resortPack in the app."""
    e = expand_bbox(south, west, north, east)
    box = f"({fmt(e[0])},{fmt(e[1])},{fmt(e[2])},{fmt(e[3])})"
    resort = ""
    if resort_id:
        m = OSM_ID.match(resort_id)
        if m:
            resort = f"{m.group(1)}({m.group(2)});"
    return ('[out:json][timeout:60];('
            f'way["piste:type"~"^(downhill|nordic|skitour)$"]{box};'
            f'relation["piste:type"~"^(downhill|nordic|skitour)$"]{box};'
            f'way["aerialway"]{box};'
            f'relation["route"="piste"]{box};'
            f'way["highway"]{box};'
            f'{resort});out geom;')


def classify_response(status, body: str):
    """Return (ok, retryable, reason). status None = network error/timeout."""
    if status is None:
        return False, True, f"network error or timeout ({body[:160]})"
    if status in (429, 502, 503, 504):
        return False, True, f"HTTP {status}"
    if status != 200:
        return False, False, f"HTTP {status}"
    head = body.lstrip()[:200].lower()
    if head.startswith("<") or "<html" in head or "<!doctype" in head:
        return False, True, "HTML body"
    try:
        data = json.loads(body)
    except ValueError:
        return False, True, "invalid JSON"
    if "runtime error" in str(data.get("remark", "")).lower():
        return False, True, "runtime error remark"
    return True, False, "ok"


def post(endpoint, query, timeout=180):
    req = urllib.request.Request(
        endpoint, data=urllib.parse.urlencode({"data": query}).encode(),
        headers={"User-Agent": USER_AGENT}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return None, f"{type(e).__name__}: {e}"


def run_query(query, label):
    """Query with retries; returns parsed JSON or None."""
    global _preferred
    attempts = len(BACKOFFS) + 1
    for i in range(attempts):
        ep = ENDPOINTS[(_preferred + i) % len(ENDPOINTS)]
        status, body = post(ep, query)
        ok, retry, reason = classify_response(status, body)
        if ok:
            # Stick with a server that works for the rest of the run.
            _preferred = ENDPOINTS.index(ep)
            return json.loads(body)
        print(f"  [{label}] attempt {i + 1}/{attempts} via {ep}: {reason}", file=sys.stderr)
        if not retry or i == attempts - 1:
            break
        time.sleep(BACKOFFS[i])
    return None


def read_extra_ids(path=ROOT / "extra-resorts.txt"):
    ids = []
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                if not OSM_ID.match(line):
                    print(f"warning: ignoring bad id {line!r}", file=sys.stderr)
                else:
                    ids.append(line)
    return ids


def extra_query(ids):
    parts = []
    for i in ids:
        m = OSM_ID.match(i)
        parts.append(f"{m.group(1)}({m.group(2)});")
    return "[out:json][timeout:60];(" + "".join(parts) + ");out tags bb;"


def element_to_resort(el):
    b = el.get("bounds")
    name = el.get("tags", {}).get("name")
    if not b or not name or el.get("type") not in ("way", "relation"):
        return None
    return {"id": f"osm-{el['type']}-{el['id']}", "name": name,
            "south": b["minlat"], "west": b["minlon"],
            "north": b["maxlat"], "east": b["maxlon"]}


def index_entry(r, file, gz_bytes, data_timestamp):
    return {
        "id": r["id"], "name": r["name"],
        "bbox": {"south": r["south"], "west": r["west"], "north": r["north"], "east": r["east"]},
        "centroid": {"lat": (r["south"] + r["north"]) / 2, "lon": (r["west"] + r["east"]) / 2},
        "file": file, "bytes": len(gz_bytes),
        "sha256": hashlib.sha256(gz_bytes).hexdigest(),
        "dataTimestamp": data_timestamp,
    }


def discover(only):
    resorts = {}
    if only:
        m = OSM_ID.match(only)
        if not m:
            sys.exit(f"bad --only id {only!r}")
        data = run_query(extra_query([only]), "lookup")
        els = data["elements"] if data else []
    else:
        data = run_query(INDEX_QUERY, "index")
        if data is None:
            sys.exit("index query failed")
        els = data["elements"]
        extra = read_extra_ids()
        if extra:
            time.sleep(SLEEP_BETWEEN)
            d2 = run_query(extra_query(extra), "extra")
            els += d2["elements"] if d2 else []
    for el in els:
        r = element_to_resort(el)
        if r:
            resorts[r["id"]] = r
    return sorted(resorts.values(), key=lambda r: r["name"].lower())


def previous_file(file):
    try:
        with urllib.request.urlopen(urllib.request.Request(
                RELEASE_URL + file, headers={"User-Agent": USER_AGENT}), timeout=120) as r:
            return r.read()
    except Exception:
        return None


def timestamp_of(gz_bytes):
    try:
        return json.loads(gzip.decompress(gz_bytes)).get("osm3s", {}).get("timestamp_osm_base", "")
    except Exception:
        return ""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="single resort id, e.g. osm-way-461239598")
    ap.add_argument("--dry-run", action="store_true", help="print planned queries, no network")
    args = ap.parse_args(argv)

    if args.dry_run:
        print("index query:", INDEX_QUERY if not args.only else extra_query([args.only]))
        for i in read_extra_ids():
            print("extra resort:", i)
        if args.only:
            # A-Basin bounds for illustration; real run reads them from Overpass.
            print("pack query (sample bbox):",
                  pack_query(39.6102675, -105.8913495, 39.6456202, -105.8574222, args.only))
        else:
            print("pack query per resort: pack_query(bbox from index, id), 5 s apart")
        return 0

    OUT.mkdir(exist_ok=True)
    resorts = discover(args.only)
    print(f"{len(resorts)} resorts")
    entries = []
    for n, r in enumerate(resorts):
        if n:
            time.sleep(SLEEP_BETWEEN)
        file = f"{r['id']}.overpass.json.gz"
        q = pack_query(r["south"], r["west"], r["north"], r["east"], r["id"])
        print(f"[{n + 1}/{len(resorts)}] {r['id']} {r['name']}")
        data = run_query(q, r["id"])
        if data is not None:
            gz = gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0)
            (OUT / file).write_bytes(gz)
        else:
            gz = previous_file(file)
            if gz is None:
                print(f"WARNING: {r['id']} failed and no previous release file; skipping",
                      file=sys.stderr)
                continue
            print(f"WARNING: {r['id']} failed; kept previous release file", file=sys.stderr)
            (OUT / file).write_bytes(gz)
        entries.append(index_entry(r, file, gz, timestamp_of(gz)))
    entries.sort(key=lambda e: e["name"].lower())
    index = {"formatVersion": 1,
             "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "resorts": entries}
    (OUT / "index.json").write_text(json.dumps(index, indent=1))
    print(f"wrote {len(entries)} packs + index.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
