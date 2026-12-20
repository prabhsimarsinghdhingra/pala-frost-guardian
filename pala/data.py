"""Open-Meteo ensemble fetcher (stdlib only).

UNVERIFIED against the live API from this sandbox: member key naming
(e.g. "temperature_2m_member01") is my recollection. Run fetch_ensemble() once
from your machine, print the raw JSON keys, and adjust parse_ensemble() if
they differ. Attribution (CC BY 4.0) must appear in the README/UI.
"""
from __future__ import annotations

import datetime
import json
import time
import urllib.parse
import urllib.request

from .engine import Forecast, Hour

BASE = "https://ensemble-api.open-meteo.com/v1/ensemble"
VARS = ["temperature_2m", "dew_point_2m", "cloud_cover", "wind_speed_10m"]


def build_url(lat: float, lon: float, model: str = "icon_seamless", hours: int = 48) -> str:
    q = {
        "latitude": lat, "longitude": lon, "models": model,
        "hourly": ",".join(VARS), "forecast_hours": hours, "timezone": "Asia/Kolkata",
    }
    return BASE + "?" + urllib.parse.urlencode(q)


def night_indices(times: list[str], now_local: datetime.datetime,
                  start_hour: int = 18, end_hour: int = 8) -> list[int]:
    """Indices of hourly timestamps ("YYYY-MM-DDTHH:MM", local time) inside tonight's
    window: today start_hour -> tomorrow end_hour. Before end_hour we are still inside
    last night's window, so it starts yesterday."""
    day = now_local.date()
    if now_local.hour < end_hour:
        day = day - datetime.timedelta(days=1)
    lo = datetime.datetime.combine(day, datetime.time(start_hour))
    hi = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time(end_hour))
    out = []
    for i, s in enumerate(times):
        t = datetime.datetime.fromisoformat(s)
        if lo <= t <= hi:
            out.append(i)
    return out


def parse_ensemble(payload: dict, night_slice, fetched_at: float, source: str,
                   drop_incomplete: bool = False) -> Forecast:
    """night_slice: a slice or a list of hour indices.

    Members are matched ACROSS variables by name ("" for the control run, "01", "02", ...),
    and only members present for all four variables are used, so one member's temperature is
    never paired with another member's cloud cover if a variable has a missing column.
    """
    hourly = payload["hourly"]
    pick = (lambda col: [col[i] for i in night_slice]) if isinstance(night_slice, list) \
        else (lambda col: col[night_slice])

    def by_member(var: str) -> dict[str, list]:
        out = {}
        for k, col in hourly.items():
            if k == var:
                out[""] = col
            elif k.startswith(var + "_member"):
                out[k[len(var) + len("_member"):]] = col
        return out

    cols = [by_member(v) for v in VARS]
    common = sorted(set.intersection(*(set(c) for c in cols)))
    members = []
    n_slots = None
    for m in common:
        t, d, c, w = (cc[m] for cc in cols)
        rows = list(zip(pick(t), pick(d), pick(c), pick(w)))
        n_slots = len(rows)
        if drop_incomplete and any(None in r for r in rows):
            continue                      # keep every member the same length so hours line up
        hrs = [Hour(*r) for r in rows if None not in r]
        if hrs:
            members.append(hrs)
    labels = None
    if "time" in hourly and members and all(len(m) == n_slots for m in members):
        idx = list(night_slice) if isinstance(night_slice, list) else list(range(len(hourly["time"])))[night_slice]
        labels = [str(hourly["time"][i])[11:16] for i in idx]
    return Forecast(members=members, fetched_at=fetched_at, source=source, times=labels)


def fetch_ensemble(lat: float, lon: float, night_slice, model: str = "icon_seamless") -> Forecast:
    url = build_url(lat, lon, model)
    with urllib.request.urlopen(url, timeout=20) as r:
        payload = json.load(r)
    return parse_ensemble(payload, night_slice, time.time(), f"Open-Meteo ensemble ({model})")


IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def fetch_night_forecast(lat: float, lon: float, model: str = "icon_seamless") -> Forecast:
    """Fetch the ensemble and cut it to tonight's window (local IST). Raises on network
    or format errors; callers should catch and treat as NO_ADVICE."""
    url = build_url(lat, lon, model)
    with urllib.request.urlopen(url, timeout=20) as r:
        payload = json.load(r)
    now_local = datetime.datetime.now(IST).replace(tzinfo=None)
    idx = night_indices(payload["hourly"]["time"], now_local)
    return parse_ensemble(payload, idx, time.time(), f"Open-Meteo ensemble ({model})")


# ------------------------------------------------------------ multi-night outlook
MIN_NIGHT_HOURS = 6


def current_night_date(now_local: datetime.datetime, end_hour: int = 8) -> datetime.date:
    """Date on which the night we are in (or about to enter) started."""
    d = now_local.date()
    return d - datetime.timedelta(days=1) if now_local.hour < end_hour else d


def night_window_indices(times: list[str], day: datetime.date, start_hour: int = 18, end_hour: int = 8) -> list[int]:
    lo = datetime.datetime.combine(day, datetime.time(start_hour))
    hi = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time(end_hour))
    return [i for i, s in enumerate(times) if lo <= datetime.datetime.fromisoformat(s) <= hi]


def parse_nights(payload: dict, now_local: datetime.datetime, fetched_at: float, source: str,
                 count: int = 4) -> list[tuple[str, Forecast]]:
    """Cut one ensemble payload into up to `count` night windows. A night with fewer than
    MIN_NIGHT_HOURS usable hours, or no complete members, is skipped (never padded)."""
    times = payload["hourly"]["time"]
    first = current_night_date(now_local)
    out = []
    for k in range(count):
        day = first + datetime.timedelta(days=k)
        idx = night_window_indices(times, day)
        if len(idx) < MIN_NIGHT_HOURS:
            continue
        fc = parse_ensemble(payload, idx, fetched_at, source, drop_incomplete=True)
        if fc.members and len(fc.members[0]) >= MIN_NIGHT_HOURS:
            out.append((day.isoformat(), fc))
    return out


def fetch_nights(lat: float, lon: float, count: int = 4, model: str = "icon_seamless"
                 ) -> list[tuple[str, Forecast]]:
    """One request, up to `count` nights. Only the first 48 h were verified against the live API;
    later nights may be missing (then they are simply not returned)."""
    url = build_url(lat, lon, model, hours=24 * count + 12)
    with urllib.request.urlopen(url, timeout=25) as r:
        payload = json.load(r)
    now_local = datetime.datetime.now(IST).replace(tzinfo=None)
    return parse_nights(payload, now_local, time.time(), f"Open-Meteo ensemble ({model})", count)
