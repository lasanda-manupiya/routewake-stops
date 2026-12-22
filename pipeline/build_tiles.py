"""Build RouteWake stop-directory tiles.

Reads NaPTAN (every stop in Great Britain) and any number of GTFS feeds
(England's Bus Open Data Service, or any other operator), and writes one
small JSON file per map square ("tile") plus an index, in the format
described in ../FORMAT.md.

Usage:
    python -I build_tiles.py --naptan naptan.csv --gtfs london.zip [--gtfs other.zip ...] --out ../site/v1

Outside Britain there is no NaPTAN: the stops come from the GTFS feeds alone.
    python -I build_tiles.py --gtfs de_full.zip=de: --stop-prefix de: \
        --source "Germany: DELFI e.V. via GTFS.DE, CC BY 4.0" --out ../build/de/v1
Then merge_index.py joins each country's index into the published one.

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import sys
import zipfile

FORMAT_VERSION = 1
GRID = 0.5  # degrees: a tile is GRID x GRID

# NaPTAN StopType -> RouteWake mode. Anything else (entrances, taxi ranks,
# airports, street-level markers) is left out.
NAPTAN_MODES = {
    "BCT": "bus", "BCS": "bus", "BCQ": "bus", "BST": "bus",
    "RLY": "rail", "RPL": "rail",
    "MET": "metro", "PLT": "metro",
    "FER": "ferry", "FBT": "ferry",
}

# GTFS route_type -> mode (basic and extended types).
def gtfs_mode(route_type: str) -> str:
    try:
        t = int(route_type)
    except ValueError:
        return "bus"
    if t in (0, 5, 900, 901, 902, 903, 904, 905, 906):
        return "tram"
    if t in (1, 400, 401, 402, 403, 404, 405):
        return "metro"
    if t == 2 or 100 <= t < 200:
        return "rail"
    if t == 4 or 1000 <= t < 1100 or t == 1200:
        return "ferry"
    if t == 200 or 200 <= t < 300:
        return "coach"
    if 1100 <= t < 1200:  # flights (Norway's feed has them): not something to wake up for
        return "air"
    return "bus"


def tile_key(lat: float, lon: float) -> str:
    return f"{math.floor(lat / GRID)}_{math.floor(lon / GRID)}"


def r5(x: float) -> float:
    return round(x, 5)


class Stop:
    __slots__ = ("id", "name", "ind", "street", "loc", "lat", "lon", "mode", "code", "gtfs_only")

    def __init__(self, id, name, ind, street, loc, lat, lon, mode, code=""):
        self.id, self.name, self.ind, self.street, self.loc = id, name, ind, street, loc
        self.lat, self.lon, self.mode, self.code = lat, lon, mode, code
        self.gtfs_only = False

    def row(self):
        return [self.id, self.name, self.ind, self.street, self.loc,
                r5(self.lat), r5(self.lon), self.mode, self.code]


def osgb_to_wgs84(E: float, N: float) -> tuple[float, float]:
    """British National Grid (OSGB36) easting/northing to WGS84 lat/lon.
    Inverse transverse Mercator on Airy 1830, then a Helmert shift: about 5 m accurate."""
    a, b = 6377563.396, 6356256.909
    F0, lat0, lon0 = 0.9996012717, math.radians(49), math.radians(-2)
    N0, E0 = -100000, 400000
    e2 = 1 - (b * b) / (a * a)
    n = (a - b) / (a + b)
    lat, M = lat0, 0.0
    while True:
        lat = (N - N0 - M) / (a * F0) + lat
        Ma = (1 + n + 1.25 * n**2 + 1.25 * n**3) * (lat - lat0)
        Mb = (3 * n + 3 * n**2 + 2.625 * n**3) * math.sin(lat - lat0) * math.cos(lat + lat0)
        Mc = (1.875 * n**2 + 1.875 * n**3) * math.sin(2 * (lat - lat0)) * math.cos(2 * (lat + lat0))
        Md = (35 / 24) * n**3 * math.sin(3 * (lat - lat0)) * math.cos(3 * (lat + lat0))
        M = b * F0 * (Ma - Mb + Mc - Md)
        if abs(N - N0 - M) < 0.00001:
            break
    sl, cl, tl = math.sin(lat), math.cos(lat), math.tan(lat)
    nu = a * F0 / math.sqrt(1 - e2 * sl * sl)
    rho = a * F0 * (1 - e2) / (1 - e2 * sl * sl) ** 1.5
    eta2 = nu / rho - 1
    VII = tl / (2 * rho * nu)
    VIII = tl / (24 * rho * nu**3) * (5 + 3 * tl**2 + eta2 - 9 * tl**2 * eta2)
    IX = tl / (720 * rho * nu**5) * (61 + 90 * tl**2 + 45 * tl**4)
    X = 1 / (cl * nu)
    XI = 1 / (cl * 6 * nu**3) * (nu / rho + 2 * tl**2)
    XII = 1 / (cl * 120 * nu**5) * (5 + 28 * tl**2 + 24 * tl**4)
    XIIA = 1 / (cl * 5040 * nu**7) * (61 + 662 * tl**2 + 1320 * tl**4 + 720 * tl**6)
    dE = E - E0
    phi = lat - VII * dE**2 + VIII * dE**4 - IX * dE**6
    lam = lon0 + X * dE - XI * dE**3 + XII * dE**5 - XIIA * dE**7
    # OSGB36 -> cartesian -> Helmert -> WGS84 (GRS80)
    sp, cp = math.sin(phi), math.cos(phi)
    nu = a / math.sqrt(1 - e2 * sp * sp)
    x, y, z = nu * cp * math.cos(lam), nu * cp * math.sin(lam), (1 - e2) * nu * sp
    tx, ty, tz, s = 446.448, -125.157, 542.060, -20.4894e-6
    rx, ry, rz = (math.radians(v / 3600) for v in (0.1502, 0.2470, 0.8421))
    x2 = tx + (1 + s) * x - rz * y + ry * z
    y2 = ty + rz * x + (1 + s) * y - rx * z
    z2 = tz - ry * x + rx * y + (1 + s) * z
    a2, b2 = 6378137.0, 6356752.3141
    e22 = 1 - (b2 * b2) / (a2 * a2)
    p = math.hypot(x2, y2)
    phi = math.atan2(z2, p * (1 - e22))
    for _ in range(10):
        nu = a2 / math.sqrt(1 - e22 * math.sin(phi) ** 2)
        phi = math.atan2(z2 + e22 * nu * math.sin(phi), p)
    return math.degrees(phi), math.degrees(math.atan2(y2, x2))


def load_naptan(path: str) -> dict[str, Stop]:
    stops: dict[str, Stop] = {}
    skipped = collections.Counter()
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            mode = NAPTAN_MODES.get(row["StopType"])
            if not mode:
                skipped["type"] += 1
                continue
            if row.get("Status", "active") not in ("active", ""):
                skipped["inactive"] += 1
                continue
            try:
                lat, lon = float(row["Latitude"]), float(row["Longitude"])
            except ValueError:
                try:
                    if row.get("GridType", "UKOS") not in ("UKOS", "U", ""):
                        raise ValueError(row.get("GridType"))
                    lat, lon = osgb_to_wgs84(float(row["Easting"]), float(row["Northing"]))
                    skipped["converted_from_grid"] += 1
                except (ValueError, KeyError):
                    skipped["no_position"] += 1
                    continue
            name = row["CommonName"].strip()
            if not name:
                skipped["no_name"] += 1
                continue
            loc = row["LocalityName"].strip()
            parent = row["ParentLocalityName"].strip()
            if parent and parent.lower() not in loc.lower():
                loc = f"{loc}, {parent}" if loc else parent
            stops[row["ATCOCode"]] = Stop(
                row["ATCOCode"], name, row["Indicator"].strip(), row["Street"].strip(),
                loc, lat, lon, mode, row["NaptanCode"].strip())
    print(f"NaPTAN: kept {len(stops):,} stops; skipped {dict(skipped)}", file=sys.stderr)
    return stops


def read_csv(z: zipfile.ZipFile, name: str):
    with z.open(name) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))


def tidy_name(name: str) -> str:
    """Names a feed gives in capitals (AMPANG, KL SENTRAL) are shown as Ampang, KL Sentral;
    abbreviations stay (two letters, or no vowel: KL, LRT, MRT)."""
    name = name.strip()
    if name.isupper() and len(name) > 3:
        name = " ".join(w if len(w) <= 2 or not set(w.lower()) & set("aeiou") else w.capitalize()
                        for w in name.split())
    return name


def load_gtfs(path: str, prefix: str, stops: dict[str, Stop], stop_prefix: str = "",
              collapse_platforms: bool = False):
    """Return a list of route patterns:
    (pid, short_name, headsign, mode, agency, [stop ids]).
    Stops the GTFS feed has but NaPTAN lacks are added to `stops`.

    stop_prefix keeps IDs unique worldwide ("de:" + the feed's own ID).
    collapse_platforms: a platform or pole that has a parent station becomes that
    station, so a stop shows once in search instead of once per platform (feeds
    outside Britain rarely say which platform is which)."""
    z = zipfile.ZipFile(path)
    agencies = {r.get("agency_id", ""): r["agency_name"] for r in read_csv(z, "agency.txt")}
    routes = {}
    for r in read_csv(z, "routes.txt"):
        routes[r["route_id"]] = (
            (r.get("route_short_name") or r.get("route_long_name") or "").strip(),
            gtfs_mode(r.get("route_type", "3")),
            agencies.get(r.get("agency_id", ""), next(iter(agencies.values()), "")),
        )
    added = 0
    alias: dict[str, str] = {}  # feed stop_id -> directory stop id
    raw = list(read_csv(z, "stops.txt"))
    parents = {s["stop_id"]: s for s in raw if s.get("location_type", "0") == "1"}
    for s in raw:
        lt = s.get("location_type", "0")
        if lt not in ("", "0"):
            continue
        sid = s["stop_id"]
        src = s
        if collapse_platforms and s.get("parent_station") in parents:
            src = parents[s["parent_station"]]
        did = sid if not stop_prefix and sid in stops else stop_prefix + src["stop_id"]
        alias[sid] = did
        if did in stops:
            continue
        try:
            lat, lon = float(src["stop_lat"]), float(src["stop_lon"])
        except ValueError:
            continue
        ind = "" if src is not s else s.get("platform_code", "").strip()
        stops[did] = Stop(did, tidy_name(src["stop_name"]), ind,
                          "", "", lat, lon, "bus", src.get("stop_code", "").strip())
        stops[did].gtfs_only = True
        added += 1
    trips = {}
    for t in read_csv(z, "trips.txt"):
        trips[t["trip_id"]] = (t["route_id"], (t.get("trip_headsign") or "").strip(), t.get("direction_id", ""))

    # stop_times: grouped by trip in practice; keep a small dict to cope if not.
    seqs: dict[str, list[tuple[int, str]]] = {}
    patterns = collections.defaultdict(collections.Counter)  # (route, dir, stops) -> headsign counts
    last = None

    def flush(trip_id):
        seq = seqs.pop(trip_id, None)
        if not seq or trip_id not in trips:
            return
        seq.sort()
        ids = []
        for _, sid in seq:
            if not ids or ids[-1] != sid:
                ids.append(sid)
        if len(ids) < 2:
            return
        route_id, headsign, direction = trips[trip_id]
        patterns[(route_id, direction, tuple(ids))][headsign] += 1

    n = 0
    for st in read_csv(z, "stop_times.txt"):
        tid = st["trip_id"]
        if tid != last and last is not None and len(seqs) > 64:
            flush(last)
        last = tid
        try:
            seqno = int(st["stop_sequence"])
        except ValueError:
            continue
        sid = st["stop_id"]
        seqs.setdefault(tid, []).append((seqno, alias.get(sid, stop_prefix + sid)))
        n += 1
        if n % 5_000_000 == 0:
            print(f"  {os.path.basename(path)}: {n:,} stop times", file=sys.stderr)
    for tid in list(seqs):
        flush(tid)

    # Drop a pattern that is a contiguous part of a longer one on the same route and direction.
    by_route = collections.defaultdict(list)
    for (route_id, direction, ids), heads in patterns.items():
        by_route[(route_id, direction)].append((ids, heads))
    out = []
    for (route_id, direction), plist in by_route.items():
        plist.sort(key=lambda p: -len(p[0]))
        kept: list[tuple[tuple[str, ...], collections.Counter]] = []
        for ids, heads in plist:
            joined = "|" + "|".join(ids) + "|"
            if any(joined in ("|" + "|".join(k) + "|") for k, _ in kept):
                continue
            kept.append((ids, heads))
        short, mode, agency = routes.get(route_id, ("", "bus", ""))
        if mode == "air":
            continue
        for i, (ids, heads) in enumerate(kept):
            headsign = heads.most_common(1)[0][0]
            if not headsign and ids[-1] in stops:  # feed has no headsigns: name the last stop
                headsign = stops[ids[-1]].name
            out.append((f"{prefix}{route_id}.{direction or 0}.{i}", short, headsign, mode, agency, list(ids)))
    print(f"GTFS {os.path.basename(path)}: {len(out):,} patterns, {added:,} extra stops", file=sys.stderr)
    return out


OSM_STOP_ROLES = {"stop", "stop_exit_only", "stop_entry_only", "platform", "platform_exit_only", "platform_entry_only"}
OSM_MODES = {"train": "rail", "subway": "metro", "light_rail": "metro", "tram": "tram"}
# Lines the London GTFS feed already has with exact stop IDs.
OSM_SKIP_NETWORKS = ("London Underground", "Docklands Light Railway", "London Trams", "Tramlink")


def load_osm_routes(path: str, stops: dict[str, Stop]):
    """Rail/metro/tram stop order from an Overpass JSON dump (relations with members + their stop nodes).
    Each OSM stop is matched to the nearest NaPTAN station of a fitting mode."""
    data = json.load(open(path, encoding="utf-8"))
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in data["elements"] if e["type"] == "node"}
    cell = 0.01
    grid = collections.defaultdict(list)
    for s in stops.values():
        if s.mode in ("rail", "metro", "tram"):
            grid[(math.floor(s.lat / cell), math.floor(s.lon / cell))].append(s)

    def nearest(lat, lon, modes, max_m):
        best, best_d = None, max_m
        ci, cj = math.floor(lat / cell), math.floor(lon / cell)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for s in grid.get((ci + di, cj + dj), ()):
                    if s.mode not in modes:
                        continue
                    d = math.hypot((s.lat - lat) * 111320, (s.lon - lon) * 111320 * math.cos(math.radians(lat)))
                    if d < best_d:
                        best, best_d = s, d
        return best

    out, skipped = [], collections.Counter()
    for rel in data["elements"]:
        if rel["type"] != "relation":
            continue
        tags = rel.get("tags", {})
        mode = OSM_MODES.get(tags.get("route", ""))
        if not mode:
            continue
        network = tags.get("network", "")
        if any(n in network for n in OSM_SKIP_NETWORKS):
            skipped["in_gtfs"] += 1
            continue
        modes = ("rail",) if mode == "rail" else ("metro", "tram", "rail")
        max_m = 400 if mode == "rail" else 250
        ids = []
        for m in rel.get("members", []):
            if m["type"] != "node" or m.get("role", "") not in OSM_STOP_ROLES or m["ref"] not in nodes:
                continue
            s = nearest(*nodes[m["ref"]], modes, max_m)
            if s and (not ids or ids[-1] != s.id):
                ids.append(s.id)
        if len(ids) < 2:
            skipped["unmatched"] += 1
            continue
        if mode == "rail":  # "Southern" reads better than the internal ref "SN1"
            line = tags.get("brand") or tags.get("operator") or tags.get("ref") or tags.get("network", "")
        else:
            line = tags.get("ref") or tags.get("brand") or tags.get("operator") or tags.get("network", "")
        head = tags.get("to") or (stops[ids[-1]].name if ids[-1] in stops else "")
        out.append((f"O:{rel['id']}", line, head, mode, tags.get("operator", ""), ids))
    print(f"OSM {os.path.basename(path)}: {len(out):,} patterns; skipped {dict(skipped)}", file=sys.stderr)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--naptan", help="NaPTAN CSV (Britain only)")
    ap.add_argument("--gtfs", action="append", default=[], help="path[=prefix]")
    ap.add_argument("--osm", action="append", default=[], help="Overpass JSON with route relations")
    ap.add_argument("--stop-prefix", default="",
                    help="prefix for GTFS stop IDs, e.g. de: (outside Britain); 'feed' = each feed's own prefix")
    ap.add_argument("--collapse-platforms", action="store_true",
                    help="show a station once, not once per platform (feeds without platform labels)")
    ap.add_argument("--source", action="append", default=[], help="credit line for index.json sources")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if not args.naptan and not args.gtfs:
        ap.error("give --naptan and/or --gtfs")

    stops = load_naptan(args.naptan) if args.naptan else {}
    patterns = []
    for spec in args.gtfs:
        path, _, prefix = spec.partition("=")
        prefix = prefix or os.path.splitext(os.path.basename(path))[0][:3] + ":"
        # "feed": each feed's stops get that feed's own prefix (many small feeds, one country).
        sp = prefix if args.stop_prefix == "feed" else args.stop_prefix
        patterns += load_gtfs(path, prefix, stops, sp, args.collapse_platforms)
    for path in args.osm:
        patterns += load_osm_routes(path, stops)

    # Stops only a GTFS feed knew: their mode comes from the lines that call there
    # (a station with trains and buses is a train station), and a stop no line
    # uses is left out.
    rank = {"rail": 0, "metro": 1, "tram": 2, "ferry": 3, "coach": 4, "bus": 5}
    served: dict[str, str] = {}
    for _, _, _, mode, _, ids in patterns:
        for i in ids:
            if i not in served or rank[mode] < rank[served[i]]:
                served[i] = mode
    unused = 0
    for sid in [k for k, s in stops.items() if s.gtfs_only]:
        if sid in served:
            stops[sid].mode = served[sid]
        else:
            del stops[sid]
            unused += 1
    if unused:
        print(f"Left out {unused:,} GTFS stops no line calls at", file=sys.stderr)

    tiles = collections.defaultdict(lambda: {"stops": [], "patterns": []})
    for s in stops.values():
        tiles[tile_key(s.lat, s.lon)]["stops"].append(s.row())
    for pid, short, head, mode, agency, ids in patterns:
        known = [i for i in ids if i in stops]
        if len(known) < 2:
            continue
        crossed = sorted({tile_key(stops[i].lat, stops[i].lon) for i in known})
        rec = [pid, short, head, mode, agency, known, crossed]
        for t in crossed:
            tiles[t]["patterns"].append(rec)

    today = dt.date.today().isoformat()
    tdir = os.path.join(args.out, "tiles")
    os.makedirs(tdir, exist_ok=True)
    index = {"v": FORMAT_VERSION, "grid": GRID, "generated": today, "tiles": {},
             "sources": ([
                 "Contains public sector information licensed under the Open Government Licence v3.0 (NaPTAN, Bus Open Data Service).",
             ] if args.naptan else []) + args.source + (
                 ["Train, metro and tram stop order: © OpenStreetMap contributors, available under the Open Database Licence (ODbL)."]
                 if args.osm else [])}
    total = 0
    for key, t in sorted(tiles.items()):
        t["stops"].sort(key=lambda r: (r[1], r[2]))
        doc = {"v": FORMAT_VERSION, "tile": key, "generated": today,
               "stopFields": ["id", "name", "indicator", "street", "locality", "lat", "lon", "mode", "code"],
               "patternFields": ["id", "line", "headsign", "mode", "operator", "stops", "tiles"],
               "stops": t["stops"], "patterns": t["patterns"]}
        data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with open(os.path.join(tdir, f"{key}.json"), "wb") as f:
            f.write(data)
        index["tiles"][key] = {"stops": len(t["stops"]), "patterns": len(t["patterns"]),
                               "bytes": len(data), "sha1": hashlib.sha1(data).hexdigest()[:12]}
        total += len(data)
    with open(os.path.join(args.out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    big = sorted(index["tiles"].items(), key=lambda kv: -kv[1]["bytes"])[:5]
    print(f"Wrote {len(tiles)} tiles, {total/1e6:.1f} MB; biggest: "
          + ", ".join(f"{k} {v['bytes']/1e6:.1f} MB" for k, v in big), file=sys.stderr)


if __name__ == "__main__":
    main()
