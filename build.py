#!/usr/bin/env python3
"""Build a one-page list of upcoming events from the Boston Song Sessions calendar.

The calendar shown on https://www.bostonsongsessions.org/ is a public Google
Calendar, so this reads its iCal feed (no scraping), expands recurring events,
and writes a static HTML page listing every event with its date, time, place
and links.

Usage:
    python build.py                 # next 90 days -> site/index.html
    python build.py --days 180      # look further ahead
    python build.py --ics cal.ics   # use a saved feed instead of downloading
    python build.py --out other.html
"""

import argparse
import datetime as dt
import html
import re
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import json

import icalendar
import recurring_ical_events

import geocode

CAL_ID = "09hkl5nchk4svl5diespjlpq0o@group.calendar.google.com"
ICS_URL = ("https://calendar.google.com/calendar/ical/"
           + urllib.parse.quote(CAL_ID) + "/public/basic.ics")
SITE_URL = "https://www.bostonsongsessions.org/"
TZ = ZoneInfo("America/New_York")
HERE = Path(__file__).resolve().parent

URL_RE = re.compile(r"""(?:https?://|www\.)[^\s<>"']+""", re.I)
TRAILING_PUNCT = ".,;:!?)]}'\""


# ---------------------------------------------------------------- reading

def fetch_ics(path=None):
    if path:
        return Path(path).read_bytes()
    req = urllib.request.Request(ICS_URL, headers={"User-Agent": "song-session-lister/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def to_local(value):
    """Return (datetime in Boston time, is_all_day)."""
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=TZ)
        return value.astimezone(TZ), False
    return dt.datetime.combine(value, dt.time(), TZ), True


def html_to_text(s):
    """Google descriptions are a mix of plain text and HTML; reduce to text with links."""
    hrefs = re.findall(r"""href\s*=\s*["']([^"']+)["']""", s, re.I)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "\n• ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s, [html.unescape(h) for h in hrefs]


def clean_url(u):
    u = u.rstrip(TRAILING_PUNCT)
    if u.lower().startswith("www."):
        u = "https://" + u
    return u


def google_redirect(u):
    """Unwrap https://www.google.com/url?q=REAL links that Google sometimes inserts."""
    p = urllib.parse.urlparse(u)
    if p.netloc.endswith("google.com") and p.path == "/url":
        q = urllib.parse.parse_qs(p.query).get("q")
        if q:
            return q[0]
    return u


def collect(cal_bytes, start, end):
    cal = icalendar.Calendar.from_ical(cal_bytes)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        s, allday = to_local(ev["DTSTART"].dt)
        e = None
        if ev.get("DTEND") is not None:
            e, _ = to_local(ev["DTEND"].dt)
        elif ev.get("DURATION") is not None:
            e = s + ev["DURATION"].dt
        if allday and e is not None:
            e = e - dt.timedelta(days=1)  # DTEND is exclusive for all-day events

        desc, hrefs = html_to_text(str(ev.get("DESCRIPTION", "")))
        links = []
        for u in hrefs + URL_RE.findall(desc):
            u = clean_url(google_redirect(u))
            if u.startswith(("http://", "https://")) and u not in links:
                links.append(u)

        attach = []
        atts = ev.get("ATTACH") or []
        if not isinstance(atts, list):
            atts = [atts]
        for a in atts:
            url = str(a)
            name = a.params.get("FILENAME") if hasattr(a, "params") else None
            if url.startswith("http"):
                attach.append((name or "attachment", url))

        out.append({
            "start": s, "end": e, "allday": allday,
            "title": str(ev.get("SUMMARY", "(untitled)")).strip(),
            "location": str(ev.get("LOCATION", "")).strip(),
            "desc": desc, "links": links, "attach": attach,
        })
    out.sort(key=lambda x: (x["start"], not x["allday"], x["title"].lower()))
    return out


# ---------------------------------------------------------------- writing

def esc(s):
    return html.escape(s, quote=True)


def fmt_time(t):
    s = t.strftime("%I:%M").lstrip("0")
    s = s[:-3] if s.endswith(":00") else s
    return s + ("am" if t.hour < 12 else "pm")


def time_range(ev):
    s, e = ev["start"], ev["end"]
    if ev["allday"]:
        if e and e.date() > s.date():
            return "all day, through " + e.strftime("%a %b ") + str(e.day)
        return "all day"
    if not e or e == s:
        return fmt_time(s)
    if e.date() != s.date():
        return f"{fmt_time(s)} – {e.strftime('%a')} {fmt_time(e)}"
    a, b = fmt_time(s), fmt_time(e)
    if a[-2:] == b[-2:]:
        a = a[:-2]
    return f"{a}–{b}"


def short_link_text(u):
    p = urllib.parse.urlparse(u)
    host = p.netloc.lower().removeprefix("www.")
    path = p.path.rstrip("/")
    text = host + (path if len(path) <= 28 else path[:25] + "…")
    return text


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LINKABLE_RE = re.compile(URL_RE.pattern + "|" + EMAIL_RE.pattern, re.I)


def linkify(text):
    """Escape text, turning bare URLs and email addresses into links."""
    parts, last = [], 0
    for m in LINKABLE_RE.finditer(text):
        u = m.group(0).rstrip(TRAILING_PUNCT)
        parts.append(esc(text[last:m.start()]))
        if EMAIL_RE.fullmatch(u):
            href = "mailto:" + u
        else:
            href = clean_url(google_redirect(u))
        parts.append(f'<a href="{esc(href)}">{esc(u)}</a>')
        last = m.start() + len(u)
    parts.append(esc(text[last:]))
    return "".join(parts).replace("\n", "<br>")


def preview(text, limit=220):
    """First part of a long description, cut at a word boundary."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[:limit].rsplit(" ", 1)[0] + "…"


def render_event(ev, i, place):
    title = esc(ev["title"])
    main = ev["links"][0] if ev["links"] else None
    head = f'<a class="title" href="{esc(main)}">{title}</a>' if main else f'<span class="title">{title}</span>'
    if re.search(r"cancel", ev["title"], re.I):
        head = f'<span class="cancelled">{head}</span>'
    bits = [f'<span class="time">{esc(time_range(ev))}</span> {head}']

    if ev["location"]:
        maps = "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(ev["location"])
        bits.append(f'<span class="venue"><a href="{esc(maps)}" title="Map">{esc(ev["location"])}</a></span>')

    chips = []
    for u in ev["links"][1:4]:
        chips.append(f'<a class="chip" href="{esc(u)}">{esc(short_link_text(u))}</a>')
    for name, u in ev["attach"]:
        chips.append(f'<a class="chip" href="{esc(u)}">📎 {esc(name)}</a>')
    if chips:
        bits.append('<span class="chips">' + " ".join(chips) + "</span>")

    if ev["desc"]:
        d = ev["desc"]
        if len(d) <= 300:
            bits.append(f'<div class="desc">{linkify(d)}</div>')
        else:
            bits.append(f'<details class="desc"><summary><span class="pv">{linkify(preview(d))}</span> '
                        f'<span class="more">more</span></summary>{linkify(d)}</details>')

    search = esc(" ".join([ev["title"], ev["location"], ev["desc"]]).lower())
    attrs = f'id="e{i}" data-s="{search}" data-d="{esc(ev["start"].strftime("%a %b ") + str(ev["start"].day))}"'
    if place is not None:
        attrs += f' data-p="{place}"'
    return f'<li {attrs}>' + "\n".join(bits) + "</li>"


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Boston Song Sessions – Upcoming Events</title>
<link rel="icon" href="favicon.ico" sizes="any">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<style>
body{{font:16px/1.45 Georgia,'Times New Roman',serif;max-width:52rem;margin:0 auto;padding:1rem 1.25rem 3rem;color:#222;background:#fdfbf6}}
h1{{font-size:1.7rem;margin:.5rem 0 .2rem;color:#1f4a5a}}
.sub{{color:#666;margin:0 0 1rem;font-size:.95rem}}
.controls{{position:sticky;top:0;background:#fdfbf6;padding:.5rem 0;border-bottom:1px solid #ddd;font:14px system-ui,sans-serif;z-index:1}}
.controls input{{font:14px system-ui,sans-serif;padding:3px 8px;width:16rem;max-width:70%;border:1px solid #b9c9cf;border-radius:4px}}
.controls .count{{color:#777;margin-left:.6rem}}
h2{{font-size:1.1rem;margin:1.4rem 0 .3rem;color:#1f4a5a;border-bottom:1px solid #d4e0e4}}
h2 .wk{{font-weight:normal;color:#999;font-size:.85rem}}
ul{{list-style:none;margin:0;padding:0}}
li{{margin:.25rem 0 .7rem;padding-left:1.1rem;text-indent:-1.1rem}}
li::before{{content:"\\2022";color:#2f7a8f;display:inline-block;width:1.1rem;text-indent:0}}
li>*{{text-indent:0}}
.time{{color:#555;font-variant-numeric:tabular-nums}}
.title{{font-weight:bold;color:#222}}
a.title{{text-decoration:underline;text-decoration-color:#2f7a8f;text-underline-offset:2px}}
a.title:hover{{color:#2f7a8f}}
.cancelled .title{{text-decoration:line-through;color:#888}}
.venue{{display:block;font-size:.92rem}}
.venue a{{color:#1f4a5a;text-decoration:none}}
.venue a:hover{{text-decoration:underline}}
.chips{{display:block;margin-top:.15rem}}
a.chip{{font:12px system-ui,sans-serif;color:#1f4a5a;background:#fff;border:1px solid #b9c9cf;border-radius:3px;padding:0 6px;text-decoration:none;white-space:nowrap;display:inline-block;margin:0 .2rem .2rem 0}}
a.chip:hover{{background:#eef4f6}}
.desc{{font-size:.88rem;color:#555;margin:.15rem 0 0;overflow-wrap:anywhere}}
.desc a{{color:#2f7a8f}}
details.desc summary{{cursor:pointer;list-style:none}}
details.desc summary::-webkit-details-marker{{display:none}}
details.desc .more{{font:12px system-ui,sans-serif;color:#2f7a8f;text-decoration:underline}}
details.desc[open] summary .pv{{display:none}}
details.desc[open] .more::after{{content:" (less)"}}
details.desc[open] .more{{display:block}}
.hidden{{display:none}}
.controls button{{font:13px system-ui,sans-serif;padding:2px 10px;margin-left:.6rem;border:1px solid #b9c9cf;border-radius:4px;background:#fff;color:#1f4a5a;cursor:pointer}}
.controls button:hover{{background:#eef4f6}}
.views{{margin:.6rem 0 0;font:13px system-ui,sans-serif}}
.views button{{font:13px system-ui,sans-serif;padding:2px 10px;margin-right:.3rem;border:1px solid #b9c9cf;border-radius:4px;background:#fff;color:#1f4a5a;cursor:pointer}}
.views button:hover{{background:#eef4f6}}
#map{{height:24rem;margin:.4rem 0 .2rem;border:1px solid #b9c9cf;border-radius:6px;background:#eef4f6}}
.mapnote{{font:12px system-ui,sans-serif;color:#888;margin:0 0 .5rem}}
.leaflet-popup-content{{font:13px/1.4 system-ui,sans-serif}}
.leaflet-popup-content .ev{{display:block;margin:.35rem 0 0}}
li:target{{background:#fff3c4;border-radius:4px;transition:background 2s}}
footer{{margin-top:2rem;color:#777;font-size:.85rem;font-family:system-ui,sans-serif}}
</style></head><body>
<h1>Boston Song Sessions – Upcoming Events</h1>
<p class="sub">Pub sings, chantey sings and other singing sessions around Boston, listed from the
<a href="{site}">Boston Song Sessions</a> calendar, {range}.
Always check the event's own link before you go.</p>
<div class="controls"><input id="q" type="search" placeholder="Filter (town, venue, chantey…)" autocomplete="off"><span class="count" id="n"></span>{mapbutton}</div>
<div id="mapbox" class="hidden"><div class="views"><button type="button" id="vBoston">Boston area</button>
<button type="button" id="vAll">Everything</button></div><div id="map"></div><p class="mapnote">One dot per venue; bigger dots have more events.
Click a dot to see its events. The filter above also filters the map.{unmapped}</p></div>
{body}
<footer>
<p>Generated {now} from the <a href="{site}">Boston Song Sessions</a> public Google Calendar
(<a href="{ics}">iCal feed</a> — add it to your own calendar app to subscribe).
This is an unofficial list; the calendar's maintainers are the source of truth.</p>
<p>You might also be interested in my <a href="https://erich666.github.io/folkstuff/">folk &amp; trad music calendar</a>
for Somerville and Cambridge, or my <a href="https://erich666.github.io/facone/">Folk Arts Center calendar page</a>.</p>
<p>Source code and documentation at:
<a href="https://github.com/erich666/boston_song_sessions">https://github.com/erich666/boston_song_sessions</a></p>
<p>This is a not-for-profit hobby project. The page has no ads, tracking, or analytics, and it collects
and stores nothing about its visitors, not even in your own browser. (GitHub, which hosts it, keeps
standard server logs.){mapprivacy}</p>
</footer>
<script>
// The page is rebuilt early each morning, but GitHub sometimes runs that late or skips it.
// So the browser works out today's date in Boston itself: earlier days are hidden, and
// "today" and "tomorrow" go on the right days, whenever the page was built.
const todayISO=new Intl.DateTimeFormat('en-CA',{{timeZone:'America/New_York'}}).format(new Date());
const tomISO=new Date(Date.parse(todayISO+'T12:00:00Z')+864e5).toISOString().slice(0,10);
document.querySelectorAll('section[data-date]').forEach(s=>{{
  s.querySelectorAll('.wk').forEach(x=>x.remove());const d=s.dataset.date,h2=s.querySelector('h2');
  if(d<todayISO)s.classList.add('past');
  else if(d===todayISO)h2.insertAdjacentHTML('beforeend',' <span class=wk>today</span>');
  else if(d===tomISO)h2.insertAdjacentHTML('beforeend',' <span class=wk>tomorrow</span>');
}});
const q=document.getElementById('q'),n=document.getElementById('n');
function f(){{const t=q.value.toLowerCase().trim();let c=0;
document.querySelectorAll('section').forEach(sec=>{{let any=0;const past=sec.classList.contains('past');
sec.querySelectorAll('li').forEach(li=>{{const ok=!past&&(!t||li.dataset.s.includes(t));li.classList.toggle('hidden',!ok);if(ok){{any=1;c++}}}});
sec.classList.toggle('hidden',!any)}});n.textContent=c+' event'+(c==1?'':'s');drawMap(true)}}
q.addEventListener('input',f);
const P={places};
let map=null,dots=[];
function vis(k){{return [...document.querySelectorAll('li[data-p="'+k+'"]:not(.hidden)')]}}
function h(s){{const d=document.createElement('div');d.textContent=s;return d.innerHTML}}
function popup(k){{const p=P[k],g=new Map();
vis(k).forEach(li=>{{const key=li.querySelector('.title').textContent+' · '+li.querySelector('.time').textContent;
if(!g.has(key))g.set(key,[]);g.get(key).push(li)}});
let s='<b>'+h(p.name)+'</b>'+(p.approx?' <i>(location approximate)</i>':'');
g.forEach((lis,key)=>{{s+='<span class="ev">'+h(key)+'<br>'+lis.map(li=>'<a href="#'+li.id+'">'+h(li.dataset.d)+'</a>').join(', ')+'</span>'}});
return s}}
function drawMap(fit){{if(!map)return;const pts=[];
dots.forEach((m,k)=>{{const c=vis(k).length;if(c){{m.setRadius(5+3*Math.sqrt(c));m.addTo(map);pts.push(m.getLatLng())}}else m.remove()}});
if(fit&&pts.length)map.fitBounds(L.latLngBounds(pts),{{padding:[25,25],maxZoom:14}})}}
function initMap(){{map=L.map('map');
L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}}).addTo(map);
dots=P.map((p,k)=>L.circleMarker([p.lat,p.lon],{{color:'#1f4a5a',weight:1.5,fillColor:'#2f7a8f',fillOpacity:.55}}).bindPopup(()=>popup(k)));
drawMap(true)}}
function toggleMap(){{const box=document.getElementById('mapbox'),b=document.getElementById('mapbtn');
const show=box.classList.contains('hidden');box.classList.toggle('hidden',!show);b.textContent=show?'Hide map':'Show map';
if(!show)return;if(map){{map.invalidateSize();drawMap(true);return}}
const css=document.createElement('link');css.rel='stylesheet';css.href='leaflet/leaflet.css';
document.head.appendChild(css);
const js=document.createElement('script');js.src='leaflet/leaflet.js';
js.onload=initMap;
js.onerror=()=>{{document.getElementById('map').textContent='Sorry, the map could not be loaded.'}};document.head.appendChild(js)}}
document.getElementById('vAll').addEventListener('click',()=>drawMap(true));
document.getElementById('vBoston').addEventListener('click',()=>{{if(map)map.fitBounds([[42.25,-71.30],[42.56,-70.86]])}});
const mb=document.getElementById('mapbtn');if(mb)mb.addEventListener('click',toggleMap);
f();
</script>
</body></html>
"""


def render(events, start, end, coords=None):
    coords = coords or {}
    places, place_of, idx = [], {}, {}
    for ev in events:
        c = coords.get(ev["location"])
        if not c:
            continue
        key = (round(c["lat"], 4), round(c["lon"], 4))
        if key not in idx:
            idx[key] = len(places)
            places.append({"lat": c["lat"], "lon": c["lon"], "name": ev["location"], "approx": c.get("approx", False)})
        place_of[id(ev)] = idx[key]
    unmapped = sorted({ev["location"] or "(no location)" for ev in events if id(ev) not in place_of})
    counter = iter(range(len(events)))

    days = {}
    for ev in events:
        days.setdefault(ev["start"].date(), []).append(ev)
    today = dt.datetime.now(TZ).date()
    sections = []
    for d, evs in days.items():
        label = d.strftime("%A, %B ") + str(d.day)
        if d.year != today.year:
            label += f", {d.year}"
        # the page's script redoes these labels with the visitor's date
        tag = " <span class=wk>today</span>" if d == today else (
            " <span class=wk>tomorrow</span>" if d == today + dt.timedelta(days=1) else "")
        items = "\n".join(render_event(e, next(counter), place_of.get(id(e))) for e in evs)
        sections.append(f'<section data-date="{d.isoformat()}"><h2 id="d{d:%Y%m%d}">{esc(label)}{tag}</h2>\n<ul>\n{items}\n</ul></section>')
    if not sections:
        sections.append("<p>No events found in this period.</p>")
    last = end - dt.timedelta(days=1)
    rng = f"{start:%B} {start.day} – {last:%B} {last.day}, {last.year}"
    now = dt.datetime.now(TZ)
    has_map = bool(places)
    return PAGE.format(site=SITE_URL, ics=esc(ICS_URL), range=rng, body="\n".join(sections),
                       places=json.dumps(places, ensure_ascii=False).replace("</", "<\\/"),
                       mapbutton='<button id="mapbtn" type="button">Show map</button>' if has_map else "",
                       unmapped=(" Not on the map: " + esc("; ".join(unmapped)) + ".") if unmapped else "",
                       mapprivacy=(" If you click “Show map”, your browser then loads the map images from"
                                   " OpenStreetMap.") if has_map else "",
                       now=f"{now:%Y-%m-%d %H:%M} {now.tzname()}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=90, help="how many days ahead to list (default 90)")
    ap.add_argument("--ics", help="read this .ics file instead of downloading the feed")
    ap.add_argument("--out", default=str(HERE / "site" / "index.html"), help="output HTML file")
    args = ap.parse_args()

    today = dt.datetime.now(TZ).date()
    start = dt.datetime.combine(today, dt.time(), TZ)
    end = start + dt.timedelta(days=args.days)

    events = collect(fetch_ics(args.ics), start, end)
    coords = geocode.locate([e["location"] for e in events])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(events, start, end, coords), encoding="utf-8")
    shutil.copytree(HERE / "leaflet", out.parent / "leaflet", dirs_exist_ok=True)
    shutil.copytree(HERE / "icons", out.parent, dirs_exist_ok=True)   # tab and home-screen icons
    print(f"{len(events)} events, {start:%Y-%m-%d} to {end - dt.timedelta(days=1):%Y-%m-%d} -> {out}")


if __name__ == "__main__":
    sys.exit(main())
