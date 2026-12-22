# RouteWake stop directory

Bus stops, stations and the order lines call at them, cut into small map squares for the
RouteWake apps (Android and iPhone) to download for offline use.

- [FORMAT.md](FORMAT.md): the data files.
- [SPEC.md](SPEC.md): how the apps use them.
- `pipeline/build_tiles.py`: builds one country's files from NaPTAN and/or GTFS timetables.
- `pipeline/merge_index.py`: joins the countries into the one set the apps download.

The data is published on the `gh-pages` branch at
https://lasanda-manupiya.github.io/routewake-stops/v1/

## Countries

| Country | Data | Licence |
|---|---|---|
| Great Britain | NaPTAN, Bus Open Data Service (England), OpenStreetMap rail/metro/tram | OGL v3.0; ODbL |
| Germany | DELFI e.V. national timetable via [GTFS.DE](https://gtfs.de) (`germany/free/latest.zip`): buses, trams, U-Bahn, S-Bahn, regional and long-distance trains | CC BY 4.0 |
| India | From [India_GTFS](https://github.com/reclaimchennai/India_GTFS), only feeds with an open licence: Bengaluru BMTC, Chennai metro and suburban, Mumbai suburban rail and city metro lines (ODbL); Mumbai BEST, Pune PMPML, Hubballi-Dharwad, Davangere, Rajkot (MIT-0) | ODbL; MIT-0 |
| Netherlands | Whole country, all operators and modes, from [OVapi](https://gtfs.ovapi.nl) (`nl/gtfs-nl.zip`, NDOV open data) | free to use (OVapi README) |
| Ireland | Whole of the Republic plus cross-border routes, from the [National Transport Authority](https://www.transportforireland.ie/transitData/PT_Data.html) (`GTFS_All.zip`) | CC BY 4.0 |
| Malaysia | [data.gov.my GTFS Static](https://developer.data.gov.my/realtime-api/gtfs-static): Prasarana (Rapid KL rail and bus, MRT feeder, Rapid Penang), KTMB, BAS.MY in 10 cities | CC BY 4.0 |
| Czechia | Prague and Central Bohemia (PID): metro, trams, buses, trains, ferries, from [ROPID](https://pid.cz/o-systemu/opendata/) (`PID_GTFS.zip`) | CC BY 4.0 |
| New Zealand | Auckland Transport: buses, trains, ferries ([`gtfs.zip`](https://at.govt.nz/about-us/at-data-sources/general-transit-feed-specification)) | CC BY 4.0 |
| Switzerland | All Swiss public transport, from [opentransportdata.swiss](https://opentransportdata.swiss) (`timetable-2027-gtfs2020`) | opentransportdata.swiss terms: credit the source, and **refresh as often as they publish (about weekly)** |
| Norway | Whole country, from [Entur](https://developer.entur.org/stops-and-timetable-data/) (`rb_norway-aggregated-gtfs.zip`); flights left out | NLOD |

India feeds without a stated licence (most city buses scraped from apps and booking sites) are
left out, and so is Delhi's bus data: its portal needs a registered, approved use.

## Rebuilding

```
# Germany (about 2 minutes)
python -I pipeline/build_tiles.py --gtfs de_full.zip=de: --stop-prefix de: --collapse-platforms \
    --source "Germany: timetable data from DELFI e.V. via GTFS.DE, licensed CC BY 4.0." --out build/de/v1
# India: one --gtfs per feed, each with its own prefix
python -I pipeline/build_tiles.py --gtfs bengaluru.zip=in-bengaluru: ... --stop-prefix feed --collapse-platforms \
    --source "..." --out build/in/v1
# All countries -> the published folder (the same place listed by two countries is kept once)
python -I pipeline/merge_index.py --in build/gb/v1 --in build/de/v1 --in build/in/v1 \
    --in build/nl/v1 --in build/ie/v1 --in build/my/v1 --in build/cz/v1 --in build/nz/v1 \
    --in build/ch/v1 --in build/no/v1 --out site/v1
```

The tiles hold no times, so they don't expire; rebuild about monthly so new lines and stops
appear (GTFS.DE's free file only covers the next 30 days, so always download a fresh one).

Contains public sector information licensed under the Open Government Licence v3.0
(NaPTAN, Bus Open Data Service). Germany: DELFI e.V. via GTFS.DE, CC BY 4.0. Netherlands: OVapi.
Ireland: National Transport Authority, CC BY 4.0. Malaysia: data.gov.my, CC BY 4.0.
Czechia: ROPID (PID), CC BY 4.0. New Zealand: Auckland Transport, CC BY 4.0.
Switzerland: opentransportdata.swiss. Norway: data under NLOD distributed by Entur.
© OpenStreetMap contributors, ODbL.
