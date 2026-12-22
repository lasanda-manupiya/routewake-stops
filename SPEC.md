# RouteWake stop directory: app behaviour (Android and iPhone)

Same behaviour on both platforms. Data format: [FORMAT.md](FORMAT.md).
Golden rule: **the directory is an add-on. Alarms, search and trips must keep working exactly
as today when no tile is downloaded, the network is off, or the data is broken.** Never block
the UI or a trip on it; every failure falls back silently to today's behaviour.

## 0. Data layer

Local SQLite database `stops.db` (app-private storage):

```
tiles(key TEXT PRIMARY KEY, sha1 TEXT, generated TEXT, bytes INTEGER, last_used INTEGER, pinned INTEGER DEFAULT 0)
stops(rowid INTEGER PRIMARY KEY, id TEXT UNIQUE, tile TEXT, name TEXT, indicator TEXT, street TEXT,
      locality TEXT, lat REAL, lon REAL, mode TEXT, code TEXT)          -- index on (tile), (lat, lon)
stops_fts  USING fts4(name, indicator, street, locality, code)        -- docid = stops.rowid
patterns(id TEXT PRIMARY KEY, line TEXT, headsign TEXT, mode TEXT, operator TEXT, stops TEXT /*comma-joined ids*/, tiles TEXT)
stop_patterns(stop_id TEXT, pattern_id TEXT, pos INTEGER)              -- index on (stop_id), (pattern_id)
pattern_tiles(pattern_id TEXT, tile TEXT)                              -- index on (tile)
```

Import a tile in one transaction: delete the tile's old stops (and their FTS rows), insert the
new ones, insert-or-replace its patterns. Remove a tile: delete its stops; delete patterns
whose every tile is gone.

**Downloader** (`index.json` cached; refreshed when older than 7 days):
- Wanted tiles = the 3 x 3 squares around the user's last known location, the destination's
  square, every tile of the trip's locked pattern (section 2), plus pinned tiles.
- Download a wanted tile if missing or its `sha1` changed. Skip keys not in the index.
- Triggers: app comes to the foreground with a location; a destination is chosen; a trip starts;
  a periodic background job about once a week (Android WorkManager / iOS BGAppRefreshTask).
- Setting **"Download on Wi-Fi only"** (default off; tiles are small). Never download during
  an alarm.
- Storage cap 100 MB. Over the cap, remove the least recently used unpinned tiles. Never remove
  tiles of the running trip, of saved places, or areas the user downloaded by hand (pinned).
- `last_used` is touched whenever a tile's stops are shown or used.

**Settings > Stops and offline areas** (new screen):
- "Stop directory" on/off (default on). Off = delete the database and stop downloading.
- "Download on Wi-Fi only" switch. Storage used.
- "Downloaded areas": one row per tile, labelled with its most common locality, size, a delete
  button; pinned areas marked.
- "Download an area": opens the map; downloads the tiles covering the visible region (max 12)
  and pins them. Used for trips abroad / before travelling.
- "Data sources": shows `index.json` `sources` lines.

Privacy: a tile request reveals only a 55 km square. Add one line to the in-app privacy text.

## 1. Phase 1: stop locations

1. **Stop search.** Home search shows local stop matches first (up to 8, mode icon, label rules
   from FORMAT.md, second line street · locality, distance from the user), then the existing
   platform results. Match every typed word as a prefix (`kings* road* k*`), plus exact `code`.
   Rank: full-name prefix match, then distance from the user. Works offline.
2. **Snap to the real stop.** After a destination is set from a platform search result, a map pin
   or a saved place, if a directory stop is within 300 m (rail, metro, tram, ferry) or 80 m (bus,
   coach), show a chip "Did you mean <stop label>?" One tap replaces the destination with that stop.
3. **Stops near me on the map.** Map screen gets a "Stops" toggle (default on). When zoomed in
   enough (span under ~3 km), show stop pins in view (max 300, nearest first), styled by mode.
   Tap a pin: sheet with the stop label, the lines that call there (unique `line` values of its
   patterns, sorted naturally), and "Wake me here".
4. **Stops near the destination.** When the destination is not a stop, the place card lists up
   to 5 stops within 600 m ("Nearby stops") with mode icon and distance; tap = use that stop.
5. **Smart defaults.** When the destination becomes a stop and the user hasn't picked a radius
   for this trip: bus/coach 300 m, tram 400 m, metro 500 m, rail 1 km, ferry 1 km. For metro
   stops, show a hint suggesting the backup time alarm (GPS drops underground).
6. **Siri (iPhone).** The `WakeMeAt` place query also searches local stops ("Wake me at
   Stop K Kings Road with RouteWake").
7. Destination model gains optional `stopId` and `mode` (persisted with saved places, recents,
   schedules, history; old data without them still loads).

## 2. Phase 2: stop order

**Locking the line.** When a trip runs to a destination stop D:
- Candidates = patterns containing D (from the tiles; download the pattern's `tiles` once a
  pattern is a candidate).
- A stop is *passed* when the user comes within 60 m (bus/coach/tram) or 200 m (rail/metro/ferry)
  of it and then moves away.
- Lock the pattern when the last two passed stops appear in that order, before D, in exactly
  one candidate (or when all remaining candidates agree on the stops between the user and D).
  If the user picked a line (phase 3), it is locked from the start.
- If no pattern locks, everything below simply doesn't show.

With a locked pattern:
1. **Stops to go** = index(D) - index(last passed stop) - 1. Shown on the tracking screen
   ("3 stops to go" / "Next stop: X"), in the ongoing notification, and on iPhone in the Live
   Activity and Dynamic Island. Localised plurals.
2. **"Wake me one stop before"**: a new option in the wake picker, shown only when the destination
   is a stop. Rings when the stop before D is passed; if no pattern is locked by then, it falls
   back to the normal distance radius (default for the mode).
3. **Stop announcements**: setting "Announce stops" (default on when TalkBack/VoiceOver is
   running, otherwise off). On passing a stop: "Now passing <name>. <n> stops to go." Uses the
   existing spoken-update engine and its rules.
4. **Missed-stop rescue**: if D is passed without the alarm being stopped, the alarm/passed
   screen adds "Get off at <next stop after D>" and, when found, "To go back, use <stop>": the
   nearest stop within 200 m of that next stop that has a pattern reaching D.
5. **Wake Buddy**: the shared trip payload gains optional `stopsToGo` (int) and `destStopName`
   (string); the watcher shows "3 stops from <name>". Optional fields, old apps ignore them.

## 3. Phase 3: lines, live times, sharing

1. **Pick by line.** Home gets "Pick a line": search line names/numbers among downloaded
   patterns (plus the 3 x 3 area) -> choose direction (headsign + operator) -> ordered stop list
   (current nearest stop highlighted) -> tap a stop: destination = that stop with the pattern
   pre-locked.
2. **London live arrival time** (bus, stop IDs starting `490`, line known): every 60 s while
   tracking, ask TfL's public API which vehicle on that line reaches the next stop soonest
   (`/Line/{line}/Arrivals/{nextStopId}`), then that vehicle's `timeToStation` at D
   (`/StopPoint/{D}/Arrivals`). Show "Arrives about 14:32 (live)". No key, no personal data:
   only stop IDs and the line. Setting "Live times" (default on). Any error: hide it.
3. **Share a stop.** Stop sheet and tracking screen get "Share": link
   `https://lasanda-manupiya.github.io/routewake-stops/s/?id=<id>&n=<name>&lat=<lat>&lon=<lon>`.
   The page offers "Open in RouteWake" (`routewake://stop?id=..&n=..&lat=..&lon=..`) and the
   store badges. Both apps open `routewake://stop` with the stop as destination (confirm first).
4. **Travel mode** = "Download an area" (section 0) + the map's stop layer working offline.

## 4. Not in scope

Live data outside London (needs registered API keys), timetables / departure times.
Stop data now also covers Germany, the Netherlands, Ireland, Switzerland, Norway, Malaysia, Prague, Auckland and parts of India (README); the apps need no change for
that, as tiles are chosen by position.
