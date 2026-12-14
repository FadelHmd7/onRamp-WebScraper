"""The stalled-job check runs on one worker at a time, and only when the queue is empty."""

import fakeredis

from onramp_scraper.worker.reconcile import LOCK_KEY, Reconciler


def make(redis: fakeredis.FakeRedis, idle: bool, calls: list[str], name: str) -> Reconciler:
    return Reconciler(
        redis,
        check=lambda: calls.append(name) or [],
        queue_is_idle=lambda: idle,
        interval=60,
        name=name,
    )


def test_only_one_worker_checks_per_interval() -> None:
    redis = fakeredis.FakeRedis()
    calls: list[str] = []
    first, second = make(redis, True, calls, "w1"), make(redis, True, calls, "w2")
    assert first.tick() and not second.tick()
    assert calls == ["w1"]
    assert 50_000 < redis.pttl(LOCK_KEY) <= 60_000


def test_nothing_is_resent_while_jobs_are_queued_or_running() -> None:
    redis = fakeredis.FakeRedis()
    calls: list[str] = []
    assert not make(redis, False, calls, "w1").tick()
    assert calls == []


def test_a_failing_check_does_not_stop_the_worker() -> None:
    redis = fakeredis.FakeRedis()

    def broken() -> list[object]:
        raise RuntimeError("database down")

    reconciler = Reconciler(redis, check=broken, queue_is_idle=lambda: True, interval=60)
    assert not reconciler.tick()  # logged, not raised
