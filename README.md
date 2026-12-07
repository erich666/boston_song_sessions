# Boston Song Sessions – event list

Turns the calendar on [bostonsongsessions.org](https://www.bostonsongsessions.org/) into a
single page that lists every upcoming event (date, time, place with a map link, the
event's own links, attachments, and description), so you don't have to click each one.

**Live page:** https://erich666.github.io/boston_song_sessions/

The site's calendar is a public Google Calendar, so `build.py` reads its iCal feed
rather than scraping the page, and expands repeating events (including skipped and
moved dates) with the `recurring_ical_events` library.

## Use

```
pip install -r requirements.txt
python build.py                 # next 90 days -> site/index.html
python build.py --days 180      # further ahead
python build.py --ics saved.ics # build from a saved copy of the feed
```

The page has a filter box (type a town, venue or "chantey") and needs no server:
open `site/index.html` directly.

## Notes

- Times are shown in Boston time (America/New_York).
- An event's title links to the first URL found in its description; further URLs
  and Google Drive attachments appear as small buttons.
- Events whose status is cancelled are left out; events with "cancel" in the title
  are shown struck through.

## Map

**Show map** opens a map with one dot per venue (bigger dots have more events);
clicking a dot lists its events, linked to the list below. **Boston area** and
**Everything** change the view, and the filter box filters the map too. Nothing for
the map loads until someone clicks Show map; then the map images come from
OpenStreetMap.

- `geocode.py` turns each location into coordinates with OpenStreetMap's
  [Nominatim](https://nominatim.org/) and saves them in `geocache.json`, so each place
  is looked up only once. Locations with no address (no comma, like "Everywhere!") are
  left off the map, and the note under the map names them.
- To fix a misplaced dot, edit its `lat`/`lon` in `geocache.json` and add
  `"manual": true`; to have a place looked up again, delete its entry. New places that
  first appear in a nightly build are looked up there, but the result isn't saved back,
  so run `python build.py` locally now and then and commit `geocache.json`.
- `leaflet/` is a copy of [Leaflet](https://leafletjs.com/) 1.9.4 (BSD 2-Clause
  license, in `leaflet/LICENSE`), copied into `site/` by the build so the page doesn't
  depend on another site for the map software.

## Publishing

`.github/workflows/publish.yml` rebuilds the page every night (and on every push to
`main`) and publishes it with GitHub Pages. `site/` is not kept in git. To rebuild by
hand, use **Run workflow** on the Actions tab.

GitHub turns off scheduled workflows in a repository with no commits for 60 days. To
prevent that, each run ends with a small `keepalive` job that re-enables the workflow,
which restarts the 60-day count without any dummy commits. If the page ever stops
updating anyway (check the "Generated" date in its footer), open the Actions tab,
select **Build and publish event list**, click **Enable workflow** if GitHub shows that
button, then **Run workflow**.

This is an unofficial list; the calendar's maintainers are the source of truth.
