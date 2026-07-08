# rezerve

**Turkish/English natural-language reservation agent for Claude — with an offline fallback engine.**

`rezerve` is a small, dependency-light building block for reservation and booking
bots aimed at the Turkish market: restaurants, salons, clinics, small venues. It
gives you three things that are otherwise annoying to get right:

1. **A Turkish + English natural-language parser** (`trparse`) that pulls date,
   time and party size out of messy chat text — `"yarın akşam 8'e 4 kişilik masa"`,
   `"cuma 20:00 iki kişi"`, `"table for 3 tomorrow at 8pm"` — including Turkish
   quirks like `buçuk` (half past), suffix negation (`onaylamıyorum` ≠ `onayla`),
   and day.month vs. hour:minute disambiguation.
2. **A concurrency-safe reservation ledger** (`Ledger`) that models capacity
   correctly — overlapping bookings, pool mode *and* per-resource (staff/room)
   mode — and serialises read-check-write so two racing requests can't overbook
   the last slot.
3. **A Claude tool-use agent** (`Agent`) that wires the two together with a clean
   tool layer, plus a **deterministic offline engine** so the whole thing runs and
   demos with **zero API credits**.

The Turkish-language reservation-bot niche is almost entirely un-served by
reusable, tested open-source tooling. `rezerve` is that missing scaffold, extracted
and generalised from a production assistant.

## Install

```bash
pip install -e .            # core (stdlib only)
pip install -e ".[claude]"  # + anthropic, to use the real Claude engine
pip install -e ".[dev]"     # + pytest
```

## Try it (no API key needed)

```bash
python examples/cli_chat.py
```

```
— Kırk Kahve rezervasyon botu [mock (offline)] — çıkmak için 'q'

siz> yarın akşam 8'e 4 kişilik masa istiyorum
bot> Rezervasyonu kimin adına yazalım?
siz> Arda
bot> 9 Temmuz Perşembe 20:00, 4 kişi, Arda adına. Onaylıyor musunuz?
siz> evet
bot> Rezervasyonunuz onaylandı, sizi bekliyoruz! 🎉
```

Set `ANTHROPIC_API_KEY` (see `.env.example`) and the same demo runs on Claude with
full tool use, multi-turn changes, cancellations and handoff.

## Use it in code

```python
from rezerve import Agent, Business

biz = Business(id=1, name="Kırk Kahve", capacity=30, max_party=10)
agent = Agent(biz)   # Claude if ANTHROPIC_API_KEY is set, otherwise offline mock

answer, events = agent.reply("guest-42", "cuma 20:00 iki kişi, Arda adına")
print(answer)
# events → [{"type": "reservation_created", "reservation_id": 1}]  (notify the owner)
```

`events` is how the owner-facing side finds out something happened (new booking,
change, cancellation, handoff) — deliver them over whatever channel you like.

### Resource mode

```python
biz = Business(id=2, name="Kuaför Zerrin", resources=["Ayşe", "Zeynep"],
               duration_minutes=45, unit_label="randevu")
```

Now each named resource holds one appointment at a time, and the guest can ask for
a specific person (`"Ayşe'den saat 3'e"`).

## The parser on its own

`trparse` is pure standard library and useful without the rest:

```python
from rezerve import trparse as tp
tp.parse_time("yedi buçuk")      # datetime.time(19, 30)
tp.parse_date("öbür gün")        # two days from today
tp.parse_party("party of 6")     # 6
tp.is_yes("evet onaylıyorum")    # True
tp.is_yes("onaylamıyorum")       # False  (suffix negation)
```

## Test

```bash
pytest
```

## Architecture

```
guest message
      │
      ▼
   Agent.reply ──► Claude tool-use loop ──┐   (ANTHROPIC_API_KEY set)
      │                                    ├─► tools.execute ──► Ledger
      └──────────► mock engine (trparse) ──┘   (offline / fallback)
```

Both engines call the **same** tool executors, so booking behaviour is identical
with or without an API key. Swap `Ledger` for your own backend (Google Calendar, a
POS API, a real DB) by matching its method surface.

## License

MIT — see [LICENSE](LICENSE).
