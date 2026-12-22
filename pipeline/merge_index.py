"""Join several tile builds (one per country) into the one set the apps download.

Each input is a build folder with index.json and tiles/ (build_tiles.py --out).
A square that more than one build has (a German train to Amsterdam, an Irish
bus into Northern Ireland) is combined. The same place listed by two countries
(Amsterdam Centraal in the German and the Dutch data) is kept once: the copy
from the build with the most stops in that square wins, and every line that
called at the other copy is pointed at it.

Usage:
    python -I merge_index.py --in ../build/gb/v1 --in ../build/de/v1 --in ../build/in/v1 --out ../site/v1

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
import unicodedata

# How close two copies of one place must be, by kind of stop.
SAME_PLACE_M = {"rail": 400, "metro": 250, "tram": 120, "ferry": 250, "coach": 80, "bus": 60}
STATIONS = {"rail", "metro"}
STOPWORDS = {"bhf", "hbf", "station", "the", "und", "and", "bus", "stop", "halte"}


def words(name: str) -> set[str]:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return {w for w in re.split(r"[^a-z0-9]+", s) if len(w) >= 3 and w not in STOPWORDS}


def metres(a, b) -> float:
    dlat = (a[5] - b[5]) * 111_320
    dlon = (a[6] - b[6]) * 111_320 * math.cos(math.radians(a[5]))
    return math.hypot(dlat, dlon)


def same_place(keep, other) -> bool:
    if (keep[7] in STATIONS) != (other[7] in STATIONS):
        return False
    m = metres(keep, other)
    if m > max(SAME_PLACE_M.get(keep[7], 60), SAME_PLACE_M.get(other[7], 60)):
        return False
    if m <= 10:  # one spot, whatever each country calls it
        return True
    # Sharing only the town's name is not enough (Calais DFDS vs Calais Irish Ferries).
    a, b = words(keep[1]), words(other[1])
    return bool(a and b) and len(a & b) * 2 >= min(len(a), len(b))


def load_tile(d, key):
    with open(os.path.join(d, "tiles", f"{key}.json"), encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inputs", action="append", required=True, help="a build folder (has index.json)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    indexes = []
    for d in args.inputs:
        with open(os.path.join(d, "index.json"), encoding="utf-8") as f:
            idx = json.load(f)
        if idx.get("v") != 1 or idx.get("grid") != 0.5:
            sys.exit(f"{d}: unexpected format v={idx.get('v')} grid={idx.get('grid')}")
        indexes.append((d, idx))
    if os.path.abspath(args.out) in {os.path.abspath(d) for d in args.inputs}:
        sys.exit("--out must be a new folder, not one of the inputs")

    owners: dict[str, list[str]] = {}
    for d, idx in indexes:
        for key in idx["tiles"]:
            owners.setdefault(key, []).append(d)
    size = {d: idx["tiles"] for d, idx in indexes}

    # Pass 1: in shared squares, find places that two builds both list.
    alias: dict[str, str] = {}
    for key, dirs in owners.items():
        if len(dirs) < 2:
            continue
        kept: list[list] = []
        for d in sorted(dirs, key=lambda d: -size[d][key]["stops"]):  # the square's home country first
            new = []
            for s in load_tile(d, key)["stops"]:
                match = next((k for k in kept if same_place(k, s)), None)
                if match:
                    alias[s[0]] = match[0]
                else:
                    new.append(s)
            kept += new

    # Pass 2: write every square, folding the duplicates in.
    tdir = os.path.join(args.out, "tiles")
    os.makedirs(tdir, exist_ok=True)
    today = dt.date.today().isoformat()
    sources: list[str] = []
    for _, idx in indexes:
        for s in idx.get("sources", []):
            if s not in sources:
                sources.append(s)
    out = {"v": 1, "grid": 0.5, "generated": today, "tiles": {}, "sources": sources}

    combined = rewritten = 0
    for key in sorted(owners):
        dirs = owners[key]
        stops: dict[str, list] = {}
        pats: dict[str, list] = {}
        fields = None
        for d in dirs:
            t = load_tile(d, key)
            fields = fields or (t["stopFields"], t["patternFields"])
            for s in t["stops"]:
                if s[0] not in alias:
                    stops[s[0]] = s
            for p in t["patterns"]:
                pats[p[0]] = p
        changed = len(dirs) > 1
        for p in pats.values():
            if any(i in alias for i in p[5]):
                ids: list[str] = []
                for i in p[5]:
                    i = alias.get(i, i)
                    if not ids or ids[-1] != i:  # two copies side by side become one call
                        ids.append(i)
                p[5] = ids
                changed = True
        patterns = [p for p in pats.values() if len(p[5]) >= 2]
        if changed:
            doc = {"v": 1, "tile": key, "generated": today,
                   "stopFields": fields[0], "patternFields": fields[1],
                   "stops": sorted(stops.values(), key=lambda r: (r[1], r[2])),
                   "patterns": patterns}
            data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            combined += len(dirs) > 1
            rewritten += 1
        else:  # untouched: byte-for-byte copy, so phones that have it keep it
            with open(os.path.join(dirs[0], "tiles", f"{key}.json"), "rb") as f:
                data = f.read()
        with open(os.path.join(tdir, f"{key}.json"), "wb") as f:
            f.write(data)
        out["tiles"][key] = {"stops": len(stops), "patterns": len(patterns),
                             "bytes": len(data), "sha1": hashlib.sha1(data).hexdigest()[:12]}

    with open(os.path.join(args.out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    total = sum(v["bytes"] for v in out["tiles"].values())
    print(f"{len(out['tiles'])} tiles ({combined} combined, {rewritten} rewritten), {total/1e6:.1f} MB, "
          f"{len(alias):,} duplicate places folded, {len(sources)} source lines", file=sys.stderr)


if __name__ == "__main__":
    main()
