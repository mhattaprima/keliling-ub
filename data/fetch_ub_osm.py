import json
import ssl
import sys
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path

BBOX = {
    "south": -7.9578,
    "west": 112.6085,
    "north": -7.9482,
    "east": 112.6198,
}

OSM_MAP_JSON_URL = (
    f"https://api.openstreetmap.org/api/0.6/map.json"
    f"?bbox={BBOX['west']},{BBOX['south']},{BBOX['east']},{BBOX['north']}"
)

MIRRORS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://z.overpass-api.de/api/interpreter",
]

QUERY = f"""[out:json][timeout:45];
(
  way["building"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
  way["highway"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
  way["leisure"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
  way["landuse"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
  way["natural"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
  way["waterway"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
  way["amenity"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
  node["name"]({BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']});
);
out body;
>;
out skel qt;
"""

OUT_PATH = Path(__file__).resolve().parent / "ub-osm-raw.json"


def fetch_osm_api_json() -> dict:
    req = urllib.request.Request(
        OSM_MAP_JSON_URL,
        headers={
            "User-Agent": "KelilingUB-3DMap/1.0 (educational project)",
            "Accept": "application/json",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw)


def fetch_from_mirror(url: str) -> dict:
    data = urllib.parse.urlencode({"data": QUERY}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": "KelilingUB-3DMap/1.0 (educational project)",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw)


def save_and_report(source: str, payload: dict) -> int:
    elements = payload.get("elements", [])
    if not elements:
        raise ValueError("Empty elements list returned")
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    n_nodes = sum(1 for e in elements if e.get("type") == "node")
    n_ways = sum(1 for e in elements if e.get("type") == "way")
    n_rels = sum(1 for e in elements if e.get("type") == "relation")
    size_kb = OUT_PATH.stat().st_size / 1024
    print(f"SUCCESS from {source}")
    print(f"Saved: {OUT_PATH} ({size_kb:.1f} KB)")
    print(f"Elements: {len(elements)} total ({n_nodes} nodes, {n_ways} ways, {n_rels} relations)")
    return 0


def main() -> int:
    last_err = None
    print(f"Trying OSM API 0.6 map.json: {OSM_MAP_JSON_URL} ...", flush=True)
    try:
        payload = fetch_osm_api_json()
        return save_and_report(OSM_MAP_JSON_URL, payload)
    except Exception as exc:
        print(f"FAILED OSM API 0.6: {exc}", flush=True)
        last_err = exc

    for url in MIRRORS:
        print(f"Trying Overpass mirror: {url} ...", flush=True)
        try:
            payload = fetch_from_mirror(url)
            return save_and_report(url, payload)
        except Exception as exc:
            print(f"FAILED {url}: {exc}", flush=True)
            last_err = exc
    print(f"All OSM endpoints failed. Last error: {last_err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
