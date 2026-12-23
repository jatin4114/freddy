"""Facts for the morning brief and chat: weather (Open-Meteo, no key) for the typed city or, when none is set, where
the PC is (Windows location, else the internet address), Google Calendar (its secret iCal link),
and the week's sleep from the watch."""
import logging
import subprocess
import threading
import time
from datetime import datetime, timedelta

import requests

from .config import DATA

log = logging.getLogger("freddy.info")
CAL_URL_FILE = DATA / "calendar.url"          # the calendar's "Secret address in iCal format"; kept out of config.json

WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy", 51: "light drizzle",
       53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 71: "light snow",
       73: "snow", 75: "heavy snow", 80: "rain showers", 81: "rain showers", 82: "heavy showers",
       95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail"}


class Info:
    def __init__(self, app):
        self.app = app
        self._cache = {}
        self._locating = threading.Lock()
        threading.Thread(target=lambda: self._try(self.weather_today), daemon=True, name="weather-warm").start()

    def _cached(self, key, seconds, fn):
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < seconds:
            return hit[1]
        try:
            val = fn()
        except Exception as e:
            log.info("%s unavailable: %s", key, e)
            return hit[1] if hit else None
        self._cache[key] = (time.time(), val)
        return val

    # ---- location ------------------------------------------------------------
    def _locate(self):
        """(lat, lon, how) from the Windows location service, or from the internet address if that is off."""
        ps = ("Add-Type -AssemblyName System.Device; $w = New-Object System.Device.Location.GeoCoordinateWatcher('High');"
              "[void]$w.TryStart($false, [TimeSpan]::FromSeconds(10)); $t = 0;"
              "while (($w.Status -ne 'Ready' -or $w.Position.Location.IsUnknown) -and $t -lt 150) "
              "{ Start-Sleep -Milliseconds 100; $t++ };"
              "$l = $w.Position.Location; if (-not $l.IsUnknown) { '{0} {1}' -f $l.Latitude, $l.Longitude }; $w.Stop()")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                                 text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            lat, lon = (float(x) for x in out.split()[:2])
            return lat, lon, "Windows location"
        except Exception as e:
            log.info("Windows location unavailable (%s); using the internet address", e)
        r = requests.get("https://ipapi.co/json/", timeout=10).json()
        return float(r["latitude"]), float(r["longitude"]), "internet address"

    def _place_name(self, lat, lon):
        try:
            a = requests.get("https://nominatim.openstreetmap.org/reverse", timeout=10,
                             headers={"User-Agent": "freddy-companion/1.0"},
                             params={"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 12}).json().get("address", {})
            town = next((a[k] for k in ("suburb", "city_district", "town", "city", "village", "county") if a.get(k)), None)
            town = town and town.removesuffix(" mandal").removesuffix(" tehsil")
            region = a.get("city") if a.get("city") and a.get("city") != town else a.get("state")
            return ", ".join(x for x in (town, region) if x) or f"{lat}, {lon}"
        except Exception:
            return f"{lat}, {lon}"

    def _refresh_here(self):
        with self._locating:
            old = self.app.db.get("weather_here")
            if old and time.time() - float(old.split("|")[0]) < 600:
                return                                    # another thread just did it
            lat, lon, how = self._locate()
            lat, lon = round(lat, 2), round(lon, 2)       # about 1 km: plenty for weather, less precise to share
            if old and old.split("|")[1:3] == [str(lat), str(lon)]:
                name = old.split("|", 4)[4]
            else:
                name = self._place_name(lat, lon)
                self._cache.pop("weather", None)
            self.app.db.set("weather_here", f"{time.time():.0f}|{lat}|{lon}|{how}|{name}")
            log.info("location: %s (%s, %s) from %s", name, lat, lon, how)

    def here(self):
        """(lat, lon, name, how) of where the PC is now; refreshed in the background every 3 hours."""
        saved = self.app.db.get("weather_here")
        if not saved:
            self._refresh_here()
            saved = self.app.db.get("weather_here")
        ts, lat, lon, how, name = saved.split("|", 4)
        if time.time() - float(ts) > 3 * 3600 and not self._locating.locked():
            threading.Thread(target=lambda: self._try(self._refresh_here), daemon=True, name="locate").start()
        return float(lat), float(lon), name, how

    def _try(self, fn):
        try:
            fn()
        except Exception as e:
            log.info("weather/location lookup failed: %s", e)

    def place_text(self):
        city = (self.app.cfg.get("weather_city") or "").strip()
        if city:
            saved = self.app.db.get("weather_place")
            return saved.split("|", 3)[3] if saved and saved.split("|")[0] == city else city
        saved = self.app.db.get("weather_here")
        if not saved:
            return None
        _, _, _, how, name = saved.split("|", 4)
        return f"{name} (from {how})"

    # ---- weather -------------------------------------------------------------
    def _place(self):
        city = (self.app.cfg.get("weather_city") or "").strip()
        if not city:
            lat, lon, name, _ = self.here()
            return lat, lon, name
        saved = self.app.db.get("weather_place")
        if saved and saved.split("|")[0] == city:
            _, lat, lon, name = saved.split("|", 3)
            return float(lat), float(lon), name
        r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": city.split(",")[0], "count": 5}, timeout=10).json()
        hits = r.get("results") or []
        want = [w.strip().lower() for w in city.split(",")[1:]]
        hit = next((h for h in hits if all(w in (h.get("admin1", "") + h.get("country", "")).lower() for w in want)),
                   hits[0] if hits else None)
        if not hit:
            raise ValueError(f"city {city!r} not found")
        name = f"{hit['name']}, {hit.get('admin1') or hit.get('country')}"
        self.app.db.set("weather_place", f"{city}|{hit['latitude']}|{hit['longitude']}|{name}")
        return hit["latitude"], hit["longitude"], name

    def weather_today(self):
        def fetch():
            place = self._place()
            if not place:
                return None
            lat, lon, name = place
            d = requests.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
                "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 1,
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}).json()["daily"]
            text = (f"{WMO.get(d['weather_code'][0], 'mixed')}, {round(d['temperature_2m_min'][0])} to "
                    f"{round(d['temperature_2m_max'][0])} °C")
            rain = d.get("precipitation_probability_max", [None])[0]
            if rain is not None and rain >= 30:
                text += f", {rain}% chance of rain"
            return text
        return self._cached("weather", 1800, fetch)

    # ---- calendar --------------------------------------------------------------
    def calendar_url(self):
        try:
            return CAL_URL_FILE.read_text(encoding="utf-8").strip() or None
        except FileNotFoundError:
            return None

    def set_calendar_url(self, url):
        url = (url or "").strip()
        if url and not url.startswith("https://") or url and ".ics" not in url:
            raise ValueError("Paste the calendar's secret address in iCal format (https://... .ics)")
        CAL_URL_FILE.write_text(url, encoding="utf-8")
        self._cache.pop("calendar", None)

    def events(self, start, end):
        """[(start datetime or None for all-day, title)] between two local datetimes."""
        url = self.calendar_url()
        if not url:
            return None
        import icalendar
        import recurring_ical_events
        cal = self._cached("calendar", 900, lambda: icalendar.Calendar.from_ical(requests.get(url, timeout=15).content))
        if cal is None:
            return None
        out = []
        for ev in recurring_ical_events.of(cal).between(start, end):
            st = ev.get("DTSTART").dt
            title = str(ev.get("SUMMARY") or "event")
            if isinstance(st, datetime):
                st = st.astimezone().replace(tzinfo=None) if st.tzinfo else st
                out.append((st, title))
            else:
                out.append((None, title))
        return sorted(out, key=lambda e: (e[0] is not None, e[0] or start))

    def events_text(self, day, limit=5):
        start = datetime.combine(day, datetime.min.time())
        evs = self.events(start, start + timedelta(days=1))
        if evs is None:
            return None
        if not evs:
            return "nothing on the calendar"
        return "; ".join(f"{t:%H:%M} {title}" if t else f"{title} (all day)" for t, title in evs[:limit])

    # ---- sleep -------------------------------------------------------------------
    def sleep_week(self, now=None):
        cloud = self.app.cloud
        if not cloud.enabled:
            return None
        from .cloud import to_utc
        now = now or datetime.now()

        def fetch():
            return cloud.rest("GET", "sleep_sessions", {"end_at": f"gt.{to_utc(now - timedelta(days=7))}",
                                                       "select": "start_at,end_at,minutes", "order": "end_at.asc"}) or []
        return self._cached("sleep_week", 900, fetch)

    def sleep_week_text(self, now=None):
        rows = self.sleep_week(now)
        if not rows:
            return None
        mins = [r["minutes"] for r in rows]
        avg = sum(mins) // len(mins)
        short = sum(1 for m in mins if m < 6 * 60)
        starts = [datetime.fromisoformat(r["start_at"]).astimezone() for r in rows]
        late = max(starts, key=lambda s: (s.hour + 12) % 24)      # latest bedtime, counting past midnight
        text = f"{len(rows)} nights from the watch, average {avg // 60} h {avg % 60} min, latest bedtime {late:%H:%M}"
        if short:
            text += f", {short} night{'s' if short > 1 else ''} under 6 h"
        return text
