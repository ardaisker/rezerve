import datetime as dt

from rezerve import trparse as tp


TODAY = dt.date(2026, 7, 8)  # Wednesday


def test_party():
    assert tp.parse_party("4 kişilik masa") == 4
    assert tp.parse_party("iki kişi") == 2
    assert tp.parse_party("table for 3") == 3
    assert tp.parse_party("party of 6") == 6
    assert tp.parse_party("1,5 kişi") is None       # decimal rejected
    assert tp.parse_party("-3 kişi") is None         # negative rejected
    assert tp.parse_party("saat 20") is None         # a time, not a party


def test_date():
    assert tp.parse_date("yarın", TODAY) == dt.date(2026, 7, 9)
    assert tp.parse_date("öbür gün", TODAY) == dt.date(2026, 7, 10)
    assert tp.parse_date("cuma", TODAY) == dt.date(2026, 7, 10)   # next Friday
    assert tp.parse_date("12 temmuz", TODAY) == dt.date(2026, 7, 12)
    assert tp.parse_date("july 12", TODAY) == dt.date(2026, 7, 12)
    assert tp.parse_date("15.07", TODAY) == dt.date(2026, 7, 15)


def test_time():
    assert tp.parse_time("akşam 8") == dt.time(20, 0)
    assert tp.parse_time("saat 20") == dt.time(20, 0)
    assert tp.parse_time("20:30") == dt.time(20, 30)
    assert tp.parse_time("yedi buçuk") == dt.time(19, 30)
    assert tp.parse_time("8pm") == dt.time(20, 0)
    assert tp.parse_time("11am") == dt.time(11, 0)
    # "15.07 20:00" — the 15.07 is a date, 20:00 is the time
    assert tp.parse_time("15.07 20:00") == dt.time(20, 0)


def test_yes_no_negation():
    assert tp.is_yes("evet onaylıyorum")
    assert tp.is_yes("tamamdır")
    assert not tp.is_yes("onaylamıyorum")            # negation suffix
    assert not tp.is_yes("evet ama olmaz")           # mixed → no
    assert tp.is_no("hayır olmaz")
    assert tp.is_no("vazgeçtim")


def test_lang():
    assert tp.detect_lang("yarın akşam 4 kişi") == "tr"
    assert tp.detect_lang("table for 2 tomorrow at 8pm") == "en"
