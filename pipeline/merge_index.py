"""Join several tile builds (one per country) into the one set the apps download.

Each input is a build folder with index.json and tiles/ (build_tiles.py --out).
A square that more than one build has (a coach stop of a British operator in
Germany, a German train to Paris) is combined: stops and patterns by ID, the
later build winning when an ID repeats.

Usage:
    python -I merge_index.py --in ../build/gb/v1 --in ../build/de/v1 --in ../build/in/v1 --out ../site/v1

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sys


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

    owners: dict[str, list[str]] = {}
    for d, idx in indexes:
        for key in idx["tiles"]:
            owners.setdefault(key, []).append(d)

    if os.path.abspath(args.out) in {os.path.abspath(d) for d in args.inputs}:
        sys.exit("--out must be a new folder, not one of the inputs")
    tdir = os.path.join(args.out, "tiles")
    os.makedirs(tdir, exist_ok=True)
    today = dt.date.today().isoformat()
    sources: list[str] = []
    for _, idx in indexes:
        for s in idx.get("sources", []):
            if s not in sources:
                sources.append(s)
    out = {"v": 1, "grid": 0.5, "generated": today, "tiles": {}, "sources": sources}

    combined = 0
    for key in sorted(owners):
        dirs = owners[key]
        dest = os.path.join(tdir, f"{key}.json")
        if len(dirs) == 1:
            src = os.path.join(dirs[0], "tiles", f"{key}.json")
            shutil.copyfile(src, dest)
            with open(dest, "rb") as f:
                data = f.read()
            doc = json.loads(data)
        else:
            stops: dict[str, list] = {}
            pats: dict[str, list] = {}
            doc = None
            for d in dirs:
                with open(os.path.join(d, "tiles", f"{key}.json"), encoding="utf-8") as f:
                    t = json.load(f)
                doc = doc or t
                for s in t["stops"]:
                    stops[s[0]] = s
                for p in t["patterns"]:
                    pats[p[0]] = p
            doc = {"v": 1, "tile": key, "generated": today,
                   "stopFields": doc["stopFields"], "patternFields": doc["patternFields"],
                   "stops": sorted(stops.values(), key=lambda r: (r[1], r[2])),
                   "patterns": list(pats.values())}
            data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            with open(dest, "wb") as f:
                f.write(data)
            combined += 1
        out["tiles"][key] = {"stops": len(doc["stops"]), "patterns": len(doc["patterns"]),
                             "bytes": len(data), "sha1": hashlib.sha1(data).hexdigest()[:12]}

    with open(os.path.join(args.out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    total = sum(v["bytes"] for v in out["tiles"].values())
    print(f"{len(out['tiles'])} tiles ({combined} combined), {total/1e6:.1f} MB, {len(sources)} source lines",
          file=sys.stderr)


if __name__ == "__main__":
    main()
