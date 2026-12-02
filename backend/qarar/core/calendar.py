"""Business-day calendar with Hijri and Gregorian support (BR-CORE-12).

* Weekend days and payment-system operating hours are configurable (``QARAR_WEEKEND``, ``QARAR_PAYMENT_HOURS``).
* Holidays are stored in the ``holiday`` table. Gregorian fixed-date holidays and Hijri holidays (converted
  with the Umm al-Qura calendar) can be seeded per year; the client's calendar office adjusts any date that
  depends on moon sighting.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from hijridate import Gregorian, Hijri
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import Holiday

HIJRI_MONTHS_EN = ["Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Ula", "Jumada al-Akhirah", "Rajab",
                   "Shaban", "Ramadan", "Shawwal", "Dhu al-Qadah", "Dhu al-Hijjah"]
HIJRI_MONTHS_AR = ["محرم", "صفر", "ربيع الأول", "ربيع الآخر", "جمادى الأولى", "جمادى الآخرة", "رجب", "شعبان", "رمضان",
                   "شوال", "ذو القعدة", "ذو الحجة"]

# (month, day, length_days, name_en, name_ar) — a sample set; the client maintains the authoritative list.
HIJRI_HOLIDAYS = [
    (1, 1, 1, "Islamic New Year", "رأس السنة الهجرية"),
    (3, 12, 1, "Prophet's Birthday", "المولد النبوي الشريف"),
    (10, 1, 3, "Eid al-Fitr", "عيد الفطر"),
    (12, 10, 4, "Eid al-Adha", "عيد الأضحى"),
]
GREGORIAN_HOLIDAYS = [
    (1, 1, "New Year's Day", "رأس السنة الميلادية"),
    (5, 1, "Labour Day", "عيد العمال"),
    (11, 15, "Independence Day", "عيد الاستقلال"),
    (12, 25, "Christmas Day", "عيد الميلاد المجيد"),
]


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def hijri(d: date) -> dict[str, Any]:
    h = Gregorian(d.year, d.month, d.day).to_hijri()
    return {"year": h.year, "month": h.month, "day": h.day, "iso": f"{h.year:04d}-{h.month:02d}-{h.day:02d}",
            "en": f"{h.day} {HIJRI_MONTHS_EN[h.month - 1]} {h.year} AH", "ar": f"{h.day} {HIJRI_MONTHS_AR[h.month - 1]} {h.year} هـ"}


def holidays_for_year(year: int) -> list[tuple[date, str, str, str]]:
    out: list[tuple[date, str, str, str]] = []
    for m, d, en, ar in GREGORIAN_HOLIDAYS:
        out.append((date(year, m, d), en, ar, "gregorian"))
    # Hijri years overlapping this Gregorian year
    h_start = Gregorian(year, 1, 1).to_hijri().year
    for hy in (h_start, h_start + 1):
        for m, d, length, en, ar in HIJRI_HOLIDAYS:
            try:
                g = Hijri(hy, m, d).to_gregorian()
            except (ValueError, OverflowError):
                continue
            for k in range(length):
                day = date(g.year, g.month, g.day) + timedelta(days=k)
                if day.year == year:
                    out.append((day, en if length == 1 else f"{en} (day {k + 1})",
                                ar if length == 1 else f"{ar} (اليوم {k + 1})", "hijri"))
    return sorted(out)


def seed_year(s: Session, year: int) -> int:
    n = 0
    for day, en, ar, src in holidays_for_year(year):
        if s.get(Holiday, day) is None:
            s.add(Holiday(day=day, name_en=en, name_ar=ar, source=src))
            n += 1
    s.flush()
    return n


def holiday_map(s: Session, start: date, end: date) -> dict[date, Holiday]:
    rows = s.execute(select(Holiday).where(Holiday.day >= start, Holiday.day <= end)).scalars()
    return {h.day: h for h in rows}


def is_business_day(s: Session, d: date, _cache: dict[date, Holiday] | None = None) -> bool:
    if d.weekday() in get_settings().weekend:
        return False
    hm = _cache if _cache is not None else holiday_map(s, d, d)
    return d not in hm


def next_business_day(s: Session, d: date, *, include_today: bool = True) -> date:
    cur = d if include_today else d + timedelta(days=1)
    hm = holiday_map(s, cur, cur + timedelta(days=40))
    for _ in range(40):
        if is_business_day(s, cur, hm):
            return cur
        cur += timedelta(days=1)
    return cur


def first_business_day_of_month(s: Session, year: int, month: int) -> date:
    return next_business_day(s, date(year, month, 1))


def payment_hours() -> tuple[time, time]:
    a, b = get_settings().payment_hours.split("-")
    return time.fromisoformat(a), time.fromisoformat(b)


def month_view(s: Session, year: int, month: int) -> dict[str, Any]:
    start = date(year, month, 1)
    end = (date(year + (month == 12), month % 12 + 1, 1)) - timedelta(days=1)
    hm = holiday_map(s, start, end)
    days = []
    d = start
    while d <= end:
        h = hm.get(d)
        days.append({"date": d.isoformat(), "weekday": d.weekday(), "business_day": is_business_day(s, d, hm),
                     "weekend": d.weekday() in get_settings().weekend, "hijri": hijri(d),
                     "holiday": {"en": h.name_en, "ar": h.name_ar, "source": h.source} if h else None})
        d += timedelta(days=1)
    a, b = payment_hours()
    return {"year": year, "month": month, "timezone": get_settings().timezone, "weekend": list(get_settings().weekend),
            "payment_hours": [a.isoformat("minutes"), b.isoformat("minutes")], "days": days,
            "business_days": sum(x["business_day"] for x in days)}


def local_now() -> datetime:
    return datetime.now(tz())
