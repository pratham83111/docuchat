import pytest

from eval.retry import with_retry


def test_succeeds_after_two_failures():
    calls = {"n": 0}
    sleeps: list[float] = []

    def fn():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("boom")
        return "ok"

    assert with_retry(fn, retry_on=(ConnectionError,), sleep=sleeps.append) == "ok"
    assert sleeps == [2.0, 4.0]


def test_raises_last_error_after_attempts():
    sleeps: list[float] = []
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        raise ConnectionError(f"fail {calls['n']}")

    with pytest.raises(ConnectionError, match="fail 3"):
        with_retry(fn, attempts=3, retry_on=(ConnectionError,), sleep=sleeps.append)
    assert calls["n"] == 3
    assert sleeps == [2.0, 4.0]


def test_non_retryable_propagates_without_sleep():
    sleeps: list[float] = []

    def fn():
        raise ValueError("nope")

    with pytest.raises(ValueError):
        with_retry(fn, retry_on=(ConnectionError,), sleep=sleeps.append)
    assert sleeps == []
