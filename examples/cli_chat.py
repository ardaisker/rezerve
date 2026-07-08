"""Interactive terminal demo.

    python examples/cli_chat.py

Runs fully offline (no API key needed — the mock engine handles it). Set
ANTHROPIC_API_KEY in your environment to drive the real Claude engine instead.
Type 'q' to quit.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from rezerve import Agent, Business  # noqa: E402

biz = Business(
    id=1,
    name="Kırk Kahve",
    vertical="restoran",
    open_time="10:00",
    close_time="23:00",
    capacity=30,
    max_party=10,
    unit_label="kişi",
    info="Şehir merkezinde butik kahveci; özel gün rezervasyonları için 24 saat önce haber verin.",
)

agent = Agent(biz)
mode = "Claude" if agent.api_key else "mock (offline)"
print(f"— {biz.name} rezervasyon botu [{mode}] — çıkmak için 'q'\n")

while True:
    try:
        text = input("siz> ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if text.lower() in ("q", "quit", "exit"):
        break
    if not text:
        continue
    answer, events = agent.reply("cli-guest", text)
    print(f"bot> {answer}")
    for e in events:
        print(f"   · [owner event] {e}")
