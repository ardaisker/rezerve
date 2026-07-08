"""Reservation agent: Claude tool-use engine with an LLM-free fallback.

Create one `Agent` per business and call `reply(guest_key, text)` for each
incoming guest message. If an Anthropic API key is configured the agent drives
Claude with the tool layer in `tools.py`; otherwise it falls back to the
deterministic `mock` engine so the whole thing still runs with zero credits.
"""
from __future__ import annotations

import json
import logging
import os

from . import mock
from .ledger import Business, Ledger
from .tools import TOOL_DEFS, ToolContext, execute
from .trparse import fmt_dt

log = logging.getLogger("rezerve.agent")

DEFAULT_MODEL = "claude-sonnet-5"
MAX_TOOL_TURNS = 6


def _system(biz: Business) -> str:
    import datetime as dt
    now = dt.datetime.now()
    res = biz.resources
    return (
        f"You are the reservation assistant for {biz.name} (vertical: {biz.vertical}). "
        f"Now: {fmt_dt(now)} ({now.isoformat(timespec='minutes')}).\n"
        f"Opening hours: {biz.open_time}-{biz.close_time}. A reservation lasts ~{biz.duration_minutes} min. "
        f"At most {biz.max_party} {biz.unit_label} per booking; above that use handoff_to_owner.\n"
        + (f"Staff/resources: {', '.join(res)}. If the guest asks for someone specific pass it as "
           f"'resource' in check/create; otherwise leave it empty and the system assigns a free one.\n"
           if res else "")
        + f"Business info: {biz.info or '-'}\n\n"
        "Rules:\n"
        "1) Warm but professional, short replies (WhatsApp tone, 1-3 sentences). "
        "If the guest writes in another language, reply in that language.\n"
        "2) A booking needs date, time, party size and a name; collect missing fields in one question when you can.\n"
        "3) ALWAYS call check_availability BEFORE create_reservation, and get a spoken confirmation first.\n"
        "4) If unavailable, offer the returned alternatives; never promise an unavailable time.\n"
        "5) To change an existing booking use update_reservation (find it with list_my_reservations first) — "
        "never open a second reservation. A guest has one booking per visit; 'actually/instead/let's make it' "
        "means a change, not a new booking.\n"
        "6) Always pass ISO date-times to tools; compute 'tomorrow', 'friday' etc. yourself.\n"
        "7) Never invent facts not in the business info; if unknown, use handoff_to_owner."
    )


class Agent:
    def __init__(self, biz: Business, ledger: Ledger | None = None,
                 api_key: str | None = None, model: str = DEFAULT_MODEL):
        self.biz = biz
        self.ledger = ledger or Ledger()
        self.model = model
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self._client = None
        self._history: dict[str, list[dict]] = {}   # guest_key -> [{role, content}]

    # --- Claude engine -----------------------------------------------------
    def _get_client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.api_key)
        return self._client

    def _claude_reply(self, ctx: ToolContext, text: str) -> str:
        msgs = list(self._history.setdefault(ctx.guest_key, []))
        msgs.append({"role": "user", "content": text})
        client = self._get_client()
        for _ in range(MAX_TOOL_TURNS):
            resp = client.messages.create(
                model=self.model, max_tokens=700,
                system=_system(self.biz), tools=TOOL_DEFS, messages=msgs,
            )
            if resp.stop_reason != "tool_use":
                answer = "".join(b.text for b in resp.content if b.type == "text").strip()
                # persist only the plain text turns so future context stays small
                hist = self._history[ctx.guest_key]
                hist.append({"role": "user", "content": text})
                hist.append({"role": "assistant", "content": answer})
                del hist[:-16]  # keep last 8 exchanges
                return answer
            msgs.append({"role": "assistant", "content": resp.content})
            results = []
            for block in resp.content:
                if block.type == "tool_use":
                    out = execute(ctx, block.name, dict(block.input))
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": json.dumps(out, ensure_ascii=False)})
            msgs.append({"role": "user", "content": results})
        return "Şu an sistemde yoğunluk var, işletme size en kısa sürede dönecek. 🙏"

    # --- public API --------------------------------------------------------
    def reply(self, guest_key: str, text: str) -> tuple[str, list[dict]]:
        ctx = ToolContext(biz=self.biz, ledger=self.ledger, guest_key=guest_key)
        if self.api_key:
            try:
                return self._claude_reply(ctx, text), ctx.events
            except Exception:
                log.exception("Claude engine failed, falling back to mock")
        return mock.reply(ctx, self._mock_state(guest_key), text), ctx.events

    def _mock_state(self, guest_key: str) -> dict:
        return self._history.setdefault("__mock__" + guest_key, {"slots": {}})  # type: ignore[return-value]
