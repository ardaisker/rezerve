"""LLM-free reservation engine.

A deterministic slot-filling fallback built entirely on `trparse`. It handles the
happy path (gather date + time + party + name → check → confirm → book) plus
cancel, with no API credits. It is intentionally simpler than the Claude engine:
its job is to keep the demo and tests runnable offline, and to serve as a graceful
fallback if the API is unreachable.
"""
from __future__ import annotations

import datetime as dt
import re

from . import trparse as tp
from .tools import ToolContext, execute


def _t(state: dict, tr: str, en: str) -> str:
    return en if state.get("lang") == "en" else tr


def _guess_name(text: str) -> str | None:
    t = text.strip()
    m = re.search(r"(?:ad[ıi]m|ben(?:im)?|ismim|my name is|i am|i'm|this is)\s+([A-Za-zÇĞİÖŞÜçğıöşü]+)",
                  t, re.IGNORECASE)
    if m:
        return m.group(1).capitalize()
    # a short reply with no digits, given as an answer to "your name?" → treat as the name
    if not re.search(r"\d", t) and 1 <= len(t.split()) <= 3 and len(t) <= 30:
        cleaned = re.sub(r"[^A-Za-zÇĞİÖŞÜçğıöşü\s]", "", t).strip()
        if cleaned and cleaned.lower() not in tp.YES_WORDS + tp.NO_WORDS:
            return " ".join(w.capitalize() for w in cleaned.split())
    return None


def _fmt(ctx: ToolContext, x: dt.datetime, state: dict) -> str:
    return tp.fmt_dt_en(x) if state.get("lang") == "en" else tp.fmt_dt(x)


def reply(ctx: ToolContext, state: dict, text: str) -> str:
    state.setdefault("slots", {})
    if tp.detect_lang(text) == "en":
        state["lang"] = "en"
    slots = state["slots"]

    # --- cancel ------------------------------------------------------------
    if tp.wants_cancel(text) and not state.get("pending"):
        rows = ctx.ledger.guest_upcoming(ctx.biz, ctx.guest_key)
        if not rows:
            return _t(state, "Kaydınıza ulaşamadım; aktif rezervasyonunuz görünmüyor.",
                      "I couldn't find an active reservation for you.")
        out = execute(ctx, "cancel_reservation", {"reservation_id": rows[0].id})
        state.clear()
        return _t(state, f"{_fmt(ctx, rows[0].starts_at, state)} rezervasyonunuz iptal edildi. 🙏",
                  f"Your reservation for {_fmt(ctx, rows[0].starts_at, state)} is cancelled. 🙏")

    # --- awaiting confirmation --------------------------------------------
    if state.get("pending"):
        if tp.is_yes(text):
            p = state["pending"]
            out = execute(ctx, "create_reservation", {
                "start": p["start"], "party": p["party"], "guest_name": p["name"]})
            state.clear()
            if out.get("ok"):
                return _t(state, "Rezervasyonunuz onaylandı, sizi bekliyoruz! 🎉",
                          "Your reservation is confirmed, see you soon! 🎉")
            return _t(state, "Maalesef o slot az önce doldu, başka bir saat deneyelim mi?",
                      "Sorry, that slot just filled up — shall we try another time?")
        if tp.is_no(text):
            state["pending"] = None
            return _t(state, "Tamam, neyi değiştirelim — tarih, saat ya da kişi sayısı?",
                      "Sure — what should we change: the date, time or party size?")

    # --- collect slots -----------------------------------------------------
    d = tp.parse_date(text)
    if d:
        slots["date"] = d.isoformat()
    ti = tp.parse_time(text)
    if ti:
        slots["time"] = ti.isoformat(timespec="minutes")
    pa = tp.parse_party(text)
    if pa:
        slots["party"] = pa
    if "name" not in slots and slots.get("date") and slots.get("time") and slots.get("party"):
        n = _guess_name(text)
        if n:
            slots["name"] = n

    # --- ask for the next missing field -----------------------------------
    if not slots.get("date"):
        return _t(state, "Memnuniyetle! Hangi gün için rezervasyon istersiniz?",
                  "Happy to help! What day would you like to book?")
    if not slots.get("time"):
        return _t(state, "Saat kaç için ayarlayalım?", "What time shall I set it for?")
    if not slots.get("party"):
        return _t(state, "Kaç kişilik olacak?", "For how many people?")

    start = dt.datetime.fromisoformat(f"{slots['date']}T{slots['time']}")
    if not slots.get("name"):
        # verify availability before asking for the name
        chk = execute(ctx, "check_availability", {"start": start.isoformat(), "party": slots["party"]})
        if not chk.get("available"):
            alts = chk.get("alternatives", [])
            state["slots"] = {"party": slots["party"]}  # reset date/time, keep party
            if alts:
                pretty = ", ".join(_fmt(ctx, dt.datetime.fromisoformat(a), state) for a in alts)
                return _t(state, f"O saat dolu. En yakın uygun saatler: {pretty}. Hangisi olur?",
                          f"That time is full. Closest options: {pretty}. Which works?")
            return _t(state, "O saat uygun değil, başka bir saat deneyelim mi?",
                      "That time isn't available — shall we try another?")
        return _t(state, "Rezervasyonu kimin adına yazalım?", "What name should I put the reservation under?")

    # --- everything present → confirm -------------------------------------
    chk = execute(ctx, "check_availability", {"start": start.isoformat(), "party": slots["party"]})
    if not chk.get("available"):
        alts = chk.get("alternatives", [])
        keep = {"party": slots["party"], "name": slots["name"]}
        state["slots"] = keep
        if alts:
            pretty = ", ".join(_fmt(ctx, dt.datetime.fromisoformat(a), state) for a in alts)
            return _t(state, f"O saat dolu. En yakın uygun saatler: {pretty}. Hangisi olur?",
                      f"That time is full. Closest options: {pretty}. Which works?")
        return _t(state, "O saat uygun değil, başka bir saat deneyelim mi?",
                  "That time isn't available — shall we try another?")
    state["pending"] = {"start": start.isoformat(), "party": slots["party"], "name": slots["name"]}
    return _t(state,
              f"{_fmt(ctx, start, state)}, {slots['party']} {ctx.biz.unit_label}, {slots['name']} adına. "
              f"Onaylıyor musunuz?",
              f"{_fmt(ctx, start, state)}, {slots['party']} for {slots['name']}. Shall I confirm?")
