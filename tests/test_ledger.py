import datetime as dt
import threading

from rezerve import Business, CapacityError, Ledger


def _tomorrow_at(hour: int) -> dt.datetime:
    d = dt.date.today() + dt.timedelta(days=1)
    return dt.datetime.combine(d, dt.time(hour, 0))


def test_capacity_blocks_overbooking():
    biz = Business(id=1, name="Test", capacity=4, duration_minutes=90)
    led = Ledger()
    start = _tomorrow_at(20)
    led.create(biz, guest_name="A", guest_key="a", party=3, start=start)
    ok, _ = led.is_available(biz, start, 2)          # 3 + 2 > 4
    assert not ok
    ok, _ = led.is_available(biz, start, 1)          # 3 + 1 == 4
    assert ok


def test_non_overlapping_slots_are_independent():
    biz = Business(id=1, name="Test", capacity=4, duration_minutes=60)
    led = Ledger()
    led.create(biz, guest_name="A", guest_key="a", party=4, start=_tomorrow_at(19))
    ok, _ = led.is_available(biz, _tomorrow_at(21), 4)   # different, non-overlapping slot
    assert ok


def test_resource_mode_one_per_resource():
    biz = Business(id=1, name="Salon", resources=["Ayşe", "Zeynep"], duration_minutes=60)
    led = Ledger()
    start = _tomorrow_at(14)
    led.create(biz, guest_name="A", guest_key="a", party=1, start=start, resource="Ayşe")
    ok, _ = led.is_available(biz, start, 1, resource="Ayşe")
    assert not ok
    ok, _ = led.is_available(biz, start, 1, resource="Zeynep")
    assert ok


def test_concurrent_creates_do_not_overbook():
    biz = Business(id=1, name="Test", capacity=1, duration_minutes=60)
    led = Ledger()
    start = _tomorrow_at(20)
    wins: list[bool] = []

    def book():
        try:
            led.create(biz, guest_name="x", guest_key="x", party=1, start=start)
            wins.append(True)
        except CapacityError:
            wins.append(False)

    threads = [threading.Thread(target=book) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(wins) == 1     # exactly one of the racing bookings succeeds
