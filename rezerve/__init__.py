"""rezerve — a Turkish/English natural-language reservation agent for Claude.

Public API:
    from rezerve import Agent, Business, Ledger

    biz = Business(id=1, name="Kırk Kahve", capacity=30)
    agent = Agent(biz)                      # uses ANTHROPIC_API_KEY if set, else mock
    answer, events = agent.reply("guest-1", "yarın akşam 8'e 4 kişi")
"""
from .agent import Agent
from .ledger import Business, CapacityError, Ledger, Reservation

__all__ = ["Agent", "Business", "Ledger", "Reservation", "CapacityError"]
__version__ = "0.1.0"
