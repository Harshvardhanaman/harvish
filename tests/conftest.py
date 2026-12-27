import pytest

from app.core.rate_limit import rate_limiter


@pytest.fixture(autouse=True)
def reset_rate_limiter() -> None:
    """Ensure every automated test starts with clean per-IP rate-limit buckets."""
    rate_limiter.reset()
