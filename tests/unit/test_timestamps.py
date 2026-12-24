"""Tests for timezone-aware timestamp primitives."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import BaseModel, ValidationError

from icm_platform.domain.primitives.timestamps import (
    Timestamp,
    ensure_utc,
    utc_now,
)


class TimestampModel(BaseModel):
    created_at: Timestamp


def test_utc_now_returns_aware_utc_datetime() -> None:
    value = utc_now()

    assert value.tzinfo is UTC
    assert value.utcoffset() == timedelta(0)


def test_ensure_utc_rejects_naive_datetime() -> None:
    value = datetime(2026, 12, 24, 12, 0, 0)

    with pytest.raises(ValueError, match="timezone-aware"):
        ensure_utc(value)


def test_timestamp_model_rejects_naive_datetime() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        TimestampModel(created_at=datetime(2026, 12, 24, 12, 0, 0))


def test_timestamp_normalizes_offset_to_utc() -> None:
    offset = timezone(timedelta(hours=5))
    value = datetime(2026, 12, 24, 17, 0, 0, tzinfo=offset)

    model = TimestampModel(created_at=value)

    assert model.created_at == datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
    assert model.created_at.tzinfo is UTC


def test_timestamp_accepts_utc_datetime() -> None:
    value = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)

    model = TimestampModel(created_at=value)

    assert model.created_at == value
