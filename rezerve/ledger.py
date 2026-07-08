"""In-memory, concurrency-safe reservation ledger.

This is the "Tier 0" backend: a self-contained booking book that needs no
external calendar or POS. It models capacity as the number of guests/appointments
a business can host at once. A reservation occupies [start, start+duration); the
summed party sizes of overlapping reservations may not exceed capacity.

Two modes:
  * pool mode   — one shared capacity (e.g. a restaurant with N covers).
  * resource mode — a fixed set of named resources (staff, rooms, chairs); each
    resource holds at most one appointment at a time.

`create` and `update` serialise their read-check-write under a per-business lock,
so two concurrent requests cannot overbook the last slot. This is enough for a
single-process server; multi-process deployments need a DB-level lock instead.
"""
from __future__ import annotations

import datetime as dt
import itertools
import threading
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Business:
    """Static configuration for one business."""
    id: int
    name: str
    open_time: str = "10:00"          # "HH:MM"
    close_time: str = "23:00"
    duration_minutes: int = 90        # how long one reservation occupies a slot
    slot_minutes: int = 30            # granularity for alternative suggestions
    capacity: int = 40                # pool mode: total concurrent guests
    max_party: int = 12               # single-reservation cap; above → handoff
    resources: list[str] = field(default_factory=list)  # non-empty → resource mode
    closed_dates: list[str] = field(default_factory=list)  # ["2026-01-01", ...]
    unit_label: str = "kişi"          # user-facing unit ("kişi", "guest", ...)
    vertical: str = "restoran"
    info: str = ""


@dataclass
class Reservation:
    id: int
    business_id: int
    guest_name: str
    guest_key: str                    # opaque per-guest channel id (phone, chat id...)
    party_size: int
    starts_at: dt.datetime
    duration_minutes: int
    status: str = "confirmed"         # confirmed | pending | cancelled
    resource: str = ""
    note: str = ""


class CapacityError(Exception):
    """Raised inside an atomic create when a capacity/rule check fails."""


def _parse_hm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


class Ledger:
    def __init__(self) -> None:
        self._rows: dict[int, Reservation] = {}
        self._ids = itertools.count(1)
        self._locks: dict[int, threading.Lock] = defaultdict(threading.Lock)

    # --- helpers -----------------------------------------------------------
    def is_closed(self, biz: Business, day: dt.date) -> bool:
        return day.isoformat() in set(biz.closed_dates)

    def day_bounds(self, biz: Business, day: dt.date) -> tuple[dt.datetime, dt.datetime]:
        return (dt.datetime.combine(day, _parse_hm(biz.open_time)),
                dt.datetime.combine(day, _parse_hm(biz.close_time)))

    def last_start(self, biz: Business, day: dt.date) -> dt.datetime:
        _, close = self.day_bounds(biz, day)
        return close - dt.timedelta(minutes=biz.duration_minutes)

    def _active(self, biz: Business, day: dt.date) -> list[Reservation]:
        lo = dt.datetime.combine(day, dt.time.min) - dt.timedelta(days=1)
        hi = dt.datetime.combine(day, dt.time.min) + dt.timedelta(days=2)
        return [r for r in self._rows.values()
                if r.business_id == biz.id and r.status in ("pending", "confirmed")
                and lo <= r.starts_at < hi]

    @staticmethod
    def _peak_load(rows, start, end, exclude_id=None) -> int:
        overlapping = [r for r in rows if r.id != exclude_id
                       and r.starts_at < end
                       and r.starts_at + dt.timedelta(minutes=r.duration_minutes) > start]
        peak = 0
        for p in sorted({start} | {r.starts_at for r in overlapping}):
            tot = sum(r.party_size for r in overlapping
                      if r.starts_at <= p < r.starts_at + dt.timedelta(minutes=r.duration_minutes))
            peak = max(peak, tot)
        return peak

    def _busy_resources(self, rows, start, end, exclude_id) -> set[str]:
        return {r.resource for r in rows if r.id != exclude_id and r.resource
                and r.starts_at < end
                and r.starts_at + dt.timedelta(minutes=r.duration_minutes) > start}

    def _free_resource(self, biz, start, rows, requested, exclude_id=None) -> str | None:
        busy = self._busy_resources(rows, start,
                                    start + dt.timedelta(minutes=biz.duration_minutes), exclude_id)
        if requested:
            return requested if requested not in busy else None
        return next((n for n in biz.resources if n not in busy), None)

    def _check(self, biz, start, party, rows, exclude_id=None, resource="") -> tuple[bool, str]:
        if party < 1:
            return False, "geçerli bir kişi sayısı gerekiyor"
        if start < dt.datetime.now():
            return False, "geçmiş bir tarih/saat"
        if self.is_closed(biz, start.date()):
            return False, "o gün işletme kapalı"
        open_dt, _ = self.day_bounds(biz, start.date())
        if start < open_dt or start > self.last_start(biz, start.date()):
            return False, (f"çalışma saatleri dışında (açılış {biz.open_time}, "
                           f"son rezervasyon {self.last_start(biz, start.date()):%H:%M})")
        if party > biz.max_party:
            return False, f"{biz.max_party} {biz.unit_label} üzeri talepler için işletme sizi arayacak"
        if biz.resources:  # resource mode
            if resource and resource not in biz.resources:
                return False, f"{resource} adında bir kayıt yok (personel: {', '.join(biz.resources)})"
            if self._free_resource(biz, start, rows, resource, exclude_id) is None:
                return False, (f"{resource} o saat dolu" if resource else "o saat tüm personel dolu")
            return True, ""
        end = start + dt.timedelta(minutes=biz.duration_minutes)
        if self._peak_load(rows, start, end, exclude_id) + party > biz.capacity:
            return False, "o saat dolu"
        return True, ""

    # --- public API --------------------------------------------------------
    def is_available(self, biz, start, party, resource="") -> tuple[bool, str]:
        return self._check(biz, start, party, self._active(biz, start.date()), resource=resource)

    def suggest_alternatives(self, biz, start, party, n=3) -> list[dt.datetime]:
        if self.is_closed(biz, start.date()):
            return []
        rows = self._active(biz, start.date())
        open_dt, _ = self.day_bounds(biz, start.date())
        step = dt.timedelta(minutes=biz.slot_minutes)
        slots, t = [], open_dt
        while t <= self.last_start(biz, start.date()):
            if t != start and self._check(biz, t, party, rows)[0]:
                slots.append(t)
            t += step
        slots.sort(key=lambda x: abs((x - start).total_seconds()))
        return slots[:n]

    def create(self, biz, *, guest_name, guest_key, party, start,
               note="", status="confirmed", resource="") -> Reservation:
        with self._locks[biz.id]:
            rows = self._active(biz, start.date())
            ok, reason = self._check(biz, start, party, rows, resource=resource)
            if not ok:
                raise CapacityError(reason)
            assigned = self._free_resource(biz, start, rows, resource) or "" if biz.resources else ""
            r = Reservation(id=next(self._ids), business_id=biz.id, guest_name=guest_name,
                            guest_key=guest_key, party_size=party, starts_at=start,
                            duration_minutes=biz.duration_minutes, note=note,
                            status=status, resource=assigned)
            self._rows[r.id] = r
            return r

    def update(self, biz, reservation_id, *, new_start=None, new_party=None) -> tuple[bool, str]:
        with self._locks[biz.id]:
            r = self._rows.get(reservation_id)
            if not r or r.business_id != biz.id or r.status not in ("pending", "confirmed"):
                return False, "aktif böyle bir rezervasyon yok"
            start = new_start or r.starts_at
            party = new_party or r.party_size
            rows = self._active(biz, start.date())
            ok, reason = self._check(biz, start, party, rows, exclude_id=r.id, resource=r.resource)
            if not ok:
                return False, reason
            r.starts_at, r.party_size = start, party
            return True, ""

    def cancel(self, biz, reservation_id) -> bool:
        r = self._rows.get(reservation_id)
        if not r or r.business_id != biz.id or r.status == "cancelled":
            return False
        r.status = "cancelled"
        return True

    def guest_upcoming(self, biz, guest_key) -> list[Reservation]:
        now = dt.datetime.now()
        return sorted((r for r in self._rows.values()
                       if r.business_id == biz.id and r.guest_key == guest_key
                       and r.status in ("pending", "confirmed") and r.starts_at >= now),
                      key=lambda r: r.starts_at)
