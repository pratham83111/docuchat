import time
from collections.abc import Callable
from typing import TypeVar

import groq

T = TypeVar("T")


def with_retry(
    fn: Callable[[], T],
    *,
    attempts: int = 5,
    base_delay: float = 2.0,
    retry_on: tuple[type[BaseException], ...] = (groq.RateLimitError, groq.APIConnectionError),
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    for i in range(attempts):
        try:
            return fn()
        except retry_on:
            if i == attempts - 1:
                raise
            sleep(base_delay * 2**i)
    raise ValueError("attempts must be at least 1")
