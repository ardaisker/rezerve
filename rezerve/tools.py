"""Tool layer shared by both engines.

Both the Claude tool-use engine and the LLM-free mock engine call the same
executors here, so behaviour (dedupe, capacity checks, change-vs-new-booking
logic) stays identical whether or not an API key is present.

Side effects that the owner should hear about (a new booking, a handoff) are
appended to `ctx.events`; the caller decides how to deliver them.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from .ledger import Business, CapacityError, Ledger
from .trparse import fmt_dt


@dataclasses.dataclass
class ToolContext:
    biz: Business
    ledger: Ledger
    guest_key: str
    events: list[dict] = dataclasses.field(default_factory=list)


TOOL_DEFS = [
    {
        "name": "check_availability",
        "description": "Check availability for a date-time and party size. "
                       "If not available, returns same-day alternative slots.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "ISO date-time, e.g. 2026-07-03T20:00"},
                "party": {"type": "integer", "description": "Number of guests / appointments"},
                "resource": {"type": "string",
                             "description": "Requested staff/resource (resource mode only). Leave empty otherwise."},
            },
            "required": ["start", "party"],
        },
    },
    {
        "name": "create_reservation",
        "description": "Persist a reservation. ALWAYS call check_availability first and get "
                       "the guest's name plus a spoken confirmation before calling this.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "ISO date-time"},
                "party": {"type": "integer"},
                "guest_name": {"type": "string"},
                "note": {"type": "string", "description": "Special request (window seat, allergy, birthday...)"},
                "resource": {"type": "string", "description": "Requested staff/resource (resource mode only)."},
                "allow_duplicate": {"type": "boolean",
                                    "description": "Set true only to intentionally open a SECOND separate "
                                                   "reservation on a day the guest already has one. For a "
                                                   "change, use update_reservation instead."},
            },
            "required": ["start", "party", "guest_name"],
        },
    },
    {
        "name": "list_my_reservations",
        "description": "List this guest's upcoming reservations (before a change or cancel).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "update_reservation",
        "description": "Change the time and/or party size of an existing reservation "
                       "(use this instead of cancel+recreate). reservation_id comes from "
                       "list_my_reservations. If the new slot is unavailable the record is kept unchanged.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reservation_id": {"type": "integer"},
                "new_start": {"type": "string", "description": "New ISO date-time (omit if unchanged)"},
                "new_party": {"type": "integer", "description": "New party size (omit if unchanged)"},
            },
            "required": ["reservation_id"],
        },
    },
    {
        "name": "cancel_reservation",
        "description": "Cancel the guest's reservation. reservation_id comes from list_my_reservations.",
        "input_schema": {
            "type": "object",
            "properties": {"reservation_id": {"type": "integer"}},
            "required": ["reservation_id"],
        },
    },
    {
        "name": "handoff_to_owner",
        "description": "Escalate anything the bot cannot resolve (large group, special event, "
                       "complaint) to the business owner.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
    },
]


def _parse_start(args: dict) -> dt.datetime:
    return dt.datetime.fromisoformat(args["start"])


def execute(ctx: ToolContext, name: str, args: dict) -> dict:
    if name == "check_availability":
        return _check(ctx, args)
    if name == "create_reservation":
        return _create(ctx, args)
    if name == "list_my_reservations":
        return _list(ctx)
    if name == "update_reservation":
        return _update(ctx, args)
    if name == "cancel_reservation":
        return _cancel(ctx, args)
    if name == "handoff_to_owner":
        ctx.events.append({"type": "handoff", "reason": args.get("reason", "")})
        return {"ok": True, "info": "Escalated to the owner; they will get back to you shortly."}
    return {"error": f"unknown tool: {name}"}


def _check(ctx: ToolContext, args: dict) -> dict:
    start, party = _parse_start(args), int(args["party"])
    ok, reason = ctx.ledger.is_available(ctx.biz, start, party, resource=args.get("resource", ""))
    out: dict = {"available": ok}
    if not ok:
        out["reason"] = reason
        out["alternatives"] = [a.isoformat(timespec="minutes")
                               for a in ctx.ledger.suggest_alternatives(ctx.biz, start, party)]
    return out


def _create(ctx: ToolContext, args: dict) -> dict:
    start, party = _parse_start(args), int(args["party"])
    existing = ctx.ledger.guest_upcoming(ctx.biz, ctx.guest_key)
    # Dedupe: same guest + same start already active → don't open a second one.
    for r in existing:
        if r.starts_at == start:
            return {"ok": True, "reservation_id": r.id, "status": r.status,
                    "duplicate": True, "when": fmt_dt(start)}
    # Same day, different time already active → probably a CHANGE; steer to update.
    if not args.get("allow_duplicate"):
        same_day = next((r for r in existing if r.starts_at.date() == start.date()), None)
        if same_day:
            return {"error": f"This guest already has an active reservation that day: "
                             f"#{same_day.id} {fmt_dt(same_day.starts_at)}. For a time/party CHANGE use "
                             f"update_reservation. For a genuinely separate second booking call "
                             f"create_reservation with allow_duplicate=true.",
                    "existing_reservation_id": same_day.id}
    try:
        r = ctx.ledger.create(ctx.biz, guest_name=args["guest_name"].strip(),
                              guest_key=ctx.guest_key, party=party, start=start,
                              note=args.get("note", ""), resource=args.get("resource", ""))
    except CapacityError as e:
        return {"error": f"not available: {e}"}
    ctx.events.append({"type": "reservation_created", "reservation_id": r.id})
    return {"ok": True, "reservation_id": r.id, "status": r.status,
            "resource": r.resource, "when": fmt_dt(start)}


def _list(ctx: ToolContext) -> dict:
    rows = ctx.ledger.guest_upcoming(ctx.biz, ctx.guest_key)
    return {"reservations": [
        {"reservation_id": r.id, "when": fmt_dt(r.starts_at), "party": r.party_size, "status": r.status}
        for r in rows
    ]}


def _update(ctx: ToolContext, args: dict) -> dict:
    rid = int(args["reservation_id"])
    rows = {r.id: r for r in ctx.ledger.guest_upcoming(ctx.biz, ctx.guest_key)}
    if rid not in rows:
        return {"error": "no such reservation for this guest"}
    new_start = dt.datetime.fromisoformat(args["new_start"]) if args.get("new_start") else None
    new_party = int(args["new_party"]) if args.get("new_party") else None
    if new_start is None and new_party is None:
        return {"error": "nothing to change was specified"}
    ok, reason = ctx.ledger.update(ctx.biz, rid, new_start=new_start, new_party=new_party)
    if not ok:
        return {"error": f"could not change: {reason}"}
    updated = rows[rid]
    ctx.events.append({"type": "reservation_updated", "reservation_id": rid})
    return {"ok": True, "reservation_id": rid, "when": fmt_dt(updated.starts_at), "party": updated.party_size}


def _cancel(ctx: ToolContext, args: dict) -> dict:
    rid = int(args["reservation_id"])
    rows = {r.id: r for r in ctx.ledger.guest_upcoming(ctx.biz, ctx.guest_key)}
    if rid not in rows:
        return {"error": "no such reservation for this guest"}
    when = rows[rid].starts_at
    if not ctx.ledger.cancel(ctx.biz, rid):
        return {"error": "could not cancel (maybe already cancelled)"}
    ctx.events.append({"type": "reservation_cancelled", "reservation_id": rid})
    return {"ok": True, "when": fmt_dt(when)}
