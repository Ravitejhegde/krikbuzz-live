"""The shared scorecard cache keeps only the newest cards, so weeks of demo matches stay in bounded memory."""
from app.matches import CardCache


def test_a_card_is_reused_until_the_next_ball():
    cache = CardCache(size=4)
    cache.put(("demo", 1), 10, {"lastSeq": 10})
    assert cache.get(("demo", 1), 10) == {"lastSeq": 10}
    assert cache.get(("demo", 1), 11) is None  # a new ball: build it again


def test_only_the_newest_cards_are_kept():
    cache = CardCache(size=3)
    for run in range(1, 101):
        cache.put(("demo", run), -1, {"run": run})
    assert len(cache) == 3
    assert cache.get(("demo", 1), -1) is None
    assert cache.get(("demo", 100), -1) == {"run": 100}


def test_a_card_in_use_is_not_the_one_dropped():
    cache = CardCache(size=2)
    cache.put(("demo", 1), 5, {"run": 1})
    cache.put(("manual", 1), 7, {"run": 1})
    cache.get(("demo", 1), 5)  # fans are still reading the demo card
    cache.put(("demo", 2), 1, {"run": 2})
    assert cache.get(("demo", 1), 5) == {"run": 1}
    assert cache.get(("manual", 1), 7) is None
