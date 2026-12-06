import random

import pytest

from faxfhir_core.retry import RetryPolicy
from faxfhir_core.storage_keys import ocr_key, original_key, page_image_key, thumbnail_key

SHA = "ab" + "cd" + "0" * 60


def test_backoff_ceiling_doubles_then_caps() -> None:
    policy = RetryPolicy(max_attempts=10, base_seconds=2, cap_seconds=60)
    assert [policy.ceiling(n) for n in range(1, 7)] == [2, 4, 8, 16, 32, 60]
    assert policy.ceiling(10_000) == 60


def test_backoff_delay_is_jittered_within_ceiling() -> None:
    policy = RetryPolicy(base_seconds=1, cap_seconds=100)
    rng = random.Random(7)
    delays = [policy.delay(4, rng) for _ in range(200)]
    assert all(0 <= d <= 8 for d in delays)
    assert len(set(delays)) > 100


def test_exhausted_after_max_attempts() -> None:
    policy = RetryPolicy(max_attempts=3)
    assert not policy.exhausted(2)
    assert policy.exhausted(3)


@pytest.mark.parametrize(
    "kwargs", [{"max_attempts": 0}, {"base_seconds": 0}, {"base_seconds": 5, "cap_seconds": 1}]
)
def test_policy_rejects_bad_config(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError, match=r"must|need"):
        RetryPolicy(**kwargs)  # type: ignore[arg-type]


def test_attempt_is_one_based() -> None:
    with pytest.raises(ValueError, match="1-based"):
        RetryPolicy().ceiling(0)


def test_keys_are_content_addressed() -> None:
    assert original_key(SHA, "application/pdf") == f"originals/ab/cd/{SHA}.pdf"
    assert original_key(SHA, "image/tiff").endswith(".tiff")
    assert page_image_key(SHA) == f"pages/ab/cd/{SHA}.png"
    assert thumbnail_key(SHA) == f"thumbs/ab/cd/{SHA}.png"
    assert ocr_key(SHA, "textract", "2026-01") == f"ocr/textract/2026-01/ab/cd/{SHA}.json"


@pytest.mark.parametrize("bad", ["", "ABC", "g" * 64, SHA.upper(), SHA + "0"])
def test_keys_reject_non_digests(bad: str) -> None:
    with pytest.raises(ValueError, match="SHA-256"):
        page_image_key(bad)


def test_keys_reject_unknown_types_and_odd_engine_names() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        original_key(SHA, "text/html")
    with pytest.raises(ValueError, match="simple tokens"):
        ocr_key(SHA, "../etc", "1")
