"""Turn event locations into map coordinates, using OpenStreetMap's Nominatim.

Results are kept in geocache.json, keyed by the location text exactly as it
appears in the calendar, so each new place is looked up only once. A place
that can't be found is stored as null and not retried. To fix a misplaced pin
by hand, edit its "lat"/"lon" in geocache.json and set "manual": true.
"""

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parent / "geocache.json"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Nominatim's usage policy asks for an identifying User-Agent and at most 1 request a second.
UA = "boston-song-sessions-list/1.0 (+https://github.com/erich666/boston_song_sessions)"
# Only accept matches in roughly New England + New York, so "Everywhere!" doesn't land in Kansas.
VIEWBOX = "-80.0,47.5,-66.5,40.4"

_last = 0.0


def _query(q):
    global _last
    wait = 1.1 - (time.time() - _last)
    if wait > 0:
        time.sleep(wait)
    url = NOMINATIM + "?" + urllib.parse.urlencode(
        {"q": q, "format": "jsonv2", "limit": 1, "viewbox": VIEWBOX, "bounded": 1, "countrycodes": "us"})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.load(r)
    finally:
        _last = time.time()
    return res[0] if res else None


def _candidates(loc):
    """Full text first, then with leading parts (usually the venue name) dropped."""
    s = re.sub(r"\s*#\s*\w+", "", loc)                 # unit numbers: "#1b", "#B1"
    s = re.sub(r"\s*\([^)]*\)", "", s)                  # "(Pilgrim Parking)"
    s = s.replace("•", ",")
    parts = [p.strip() for p in s.split(",") if p.strip()]
    seen = []
    for i in range(len(parts)):
        rest = parts[i:]
        if len(rest) < 2 and i > 0:
            break
        q = ", ".join(rest)
        if q not in seen:
            seen.append(q)
    return seen


def load():
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def save(cache):
    CACHE.write_text(json.dumps(dict(sorted(cache.items())), indent=1, ensure_ascii=False) + "\n",
                     encoding="utf-8")


def locate(locations, log=print):
    """Return {location: {"lat", "lon", "approx"} or None}, looking up only new places."""
    cache = load()
    changed = False
    for loc in sorted(set(locations)):
        if not loc or loc in cache:
            continue
        hit = None
        if "," not in loc:          # "Everywhere!", "Online": not a place
            cache[loc] = None
            changed = True
            continue
        try:
            for n, q in enumerate(_candidates(loc)):
                r = _query(q)
                if r:
                    # a street address found on the first or second try is exact; a town is approximate
                    approx = r.get("addresstype") in ("city", "town", "village", "hamlet", "suburb",
                                                      "municipality", "county", "state", "postcode")
                    hit = {"lat": round(float(r["lat"]), 6), "lon": round(float(r["lon"]), 6),
                           "approx": approx, "matched": q}
                    break
        except OSError as e:
            log(f"  geocoding unavailable ({e}); skipping the rest this time")
            break
        cache[loc] = hit
        changed = True
        log(f"  geocoded {loc!r}: " + (f"{hit['lat']},{hit['lon']}{' (approx)' if hit['approx'] else ''}"
                                       if hit else "not found"))
    if changed:
        save(cache)
    return {loc: cache.get(loc) for loc in locations}
