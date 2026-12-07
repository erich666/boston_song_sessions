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
