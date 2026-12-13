# RouteWake stop directory: data format (v1)

The stop directory is a set of static JSON files on a web host. Phones download
only the map squares ("tiles") around the user, keep them in a local SQLite
database, and work offline from then on.

Base URL (both apps): `https://lasanda-manupiya.github.io/routewake-stops/v1/`

## Tiles

The world is cut into squares of `grid` degrees (0.5 in v1: about 55 x 35 km in
Britain). A tile's key is two integers:

```
key = floor(lat / grid) + "_" + floor(lon / grid)      e.g. London Bridge 51.505,-0.086 -> "103_-1"
```

Use floor (not truncation): `floor(-0.086 / 0.5) = -1`.

## index.json

```json
{
  "v": 1, "grid": 0.5, "generated": "2026-12-13",
  "tiles": { "103_-1": { "stops": 21034, "patterns": 2210, "bytes": 2412345, "sha1": "1a2b3c4d5e6f" }, ... },
  "sources": ["Contains public sector information licensed under the Open Government Licence v3.0 (NaPTAN, Bus Open Data Service).", "..."]
}
```

- A tile missing from `tiles` has no stops: don't request it.
- `sha1` (first 12 hex chars of the file's SHA-1) changes whenever the tile changes:
  re-download a stored tile only when its sha1 differs.
- `sources` must be shown in the app (Settings > About > Data sources).

## tiles/{key}.json

```json
{
  "v": 1, "tile": "103_-1", "generated": "2026-12-13",
  "stopFields":    ["id","name","indicator","street","locality","lat","lon","mode","code"],
  "patternFields": ["id","line","headsign","mode","operator","stops","tiles"],
  "stops":    [ ["490000139D","London Bridge Station","Stop D","Borough High Street","London Bridge, London",51.50483,-0.08771,"bus","53297"], ... ],
  "patterns": [ ["L:58.0.0","43","Friern Barnet","bus","Arriva London",["490000139D","490013767E", ...],["103_-1","103_0"]], ... ]
}
```

Stops (arrays, in `stopFields` order; read by position, never by name):
- `id`: stable stop ID (NaPTAN ATCO code in Britain). Unique worldwide within the directory.
- `name`: stop or station name. `indicator`: the stop letter/position ("Stop D", "opp", "Stand 3", "->N"), may be "".
- `street`, `locality`: may be "". `lat`, `lon`: WGS84, 5 decimals.
- `mode`: one of `bus`, `coach`, `tram`, `metro`, `rail`, `ferry`.
- `code`: the short code printed on the stop / used for SMS (may be "").

Patterns: one ordered way a line runs (a route + direction + stopping pattern).
- `id`: unique pattern ID. `line`: public line name ("43", "Victoria", "Elizabeth line"), may be "".
- `headsign`: where it's heading. `mode`: as above. `operator`: may be "".
- `stops`: stop IDs in travel order. Some may lie in other tiles.
- `tiles`: every tile key the pattern's stops lie in. To have all stops of a pattern,
  the phone needs all these tiles.
- A pattern is repeated in every tile it touches (same `id`, same content): insert-or-replace by `id`.

## Display rules (both apps)

- Stop label: `name`, plus ` (indicator)` when indicator is not empty and not already in the name.
  Second line: `street · locality` (skip empty parts).
- Mode icons: bus/coach = bus, tram = tram, metro = subway, rail = train, ferry = ferry.

## Versioning

`v` is bumped only for incompatible changes; apps ignore files whose `v` they don't know
and keep working with the platform search.
