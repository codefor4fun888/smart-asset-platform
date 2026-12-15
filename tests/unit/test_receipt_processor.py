import sys
from pathlib import Path

import pytest

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2] / "ai-worker")
)

from receipt_processor import (
    normalize_amount,
    normalize_date,
    validate_receipt,
)


def sample_receipt():
    return {
        "is_receipt": True,
        "merchant": "Target",
        "transaction_date": "2026-12-14",
        "subtotal": "45.00",
        "tax": "3.60",
        "total": "48.60",
        "currency": "USD",
        "category": "Office Supplies",
    }


def test_valid_receipt():
    result = validate_receipt(sample_receipt())
    assert result["merchant"] == "Target"
    assert result["total"] == "48.60"
    assert result["currency"] == "USD"
    assert result["needs_review"] is False


def test_non_receipt():
    assert validate_receipt({"is_receipt": False}) is None


@pytest.mark.parametrize("value", [
    None,
    [],
    "invalid",
    {},
])
def test_invalid_receipt(value):
    assert validate_receipt(value) is None


@pytest.mark.parametrize("value", [
    "-25.00",
    "NaN",
    "Infinity",
    "abc",
    "$25.00",
    "10.999",
    "",
    None,
])
def test_invalid_amount(value):
    assert normalize_amount(value) is None


@pytest.mark.parametrize("value,expected", [
    ("25", "25.00"),
    ("25.5", "25.50"),
    ("0", "0.00"),
    ("48.60", "48.60"),
])
def test_valid_amount(value, expected):
    assert normalize_amount(value) == expected


def test_invalid_date():
    assert normalize_date("2026-02-30") is None


def test_valid_date():
    assert normalize_date("2026-12-14") == "2026-12-14"


def test_missing_total():
    data = sample_receipt()
    data["total"] = ""
    result = validate_receipt(data)

    assert result["total"] is None
    assert result["needs_review"] is True


def test_financial_mismatch():
    data = sample_receipt()
    data["total"] = "100.00"
    result = validate_receipt(data)

    assert result["needs_review"] is True
    assert "Subtotal, tax and adjustments do not match total" in result["validation_warnings"]


def test_invalid_category():
    data = sample_receipt()
    data["category"] = "Invalid Category"
    assert validate_receipt(data)["category"] == "Other"


def test_unknown_currency():
    data = sample_receipt()
    data["currency"] = ""
    result = validate_receipt(data)

    assert result["currency"] is None
    assert result["needs_review"] is True


def test_missing_merchant():
    data = sample_receipt()
    data["merchant"] = ""
    result = validate_receipt(data)

    assert result["merchant"] is None
    assert result["needs_review"] is True


def test_currency_normalization():
    data = sample_receipt()
    data["currency"] = "usd"
    assert validate_receipt(data)["currency"] == "USD"


def test_sensitive_fields_not_retained():
    data = sample_receipt()
    data["card_number"] = "test-sensitive-value"

    result = validate_receipt(data)

    assert "card_number" not in result

@pytest.mark.parametrize("subtotal,tax,tip,fees,discount,total", [
    ("21.45", "1.77", "3.00", "0.00", "0.00", "26.22"),
    ("100.00", "8.00", "0.00", "5.00", "0.00", "113.00"),
    ("100.00", "7.20", "0.00", "0.00", "10.00", "97.20"),
    ("100.00", "8.00", "15.00", "5.00", "10.00", "118.00"),
    ("45.00", "3.60", "0.00", "0.00", "0.00", "48.60"),
])
def test_financial_adjustments(
    subtotal, tax, tip, fees, discount, total
):
    data = sample_receipt()
    data.update(
        subtotal=subtotal,
        tax=tax,
        tip=tip,
        fees=fees,
        discount=discount,
        total=total,
    )

    result = validate_receipt(data)

    assert result["needs_review"] is False
    assert result["tip"] == tip
    assert result["fees"] == fees
    assert result["discount"] == discount
    assert result["total"] == total


@pytest.mark.parametrize("field", ["tip", "fees", "discount"])
@pytest.mark.parametrize("value", ["-3.00", "NaN", "", None])
def test_invalid_adjustments(field, value):
    data = sample_receipt()
    data[field] = value

    result = validate_receipt(data)

    assert result["needs_review"] is True
    assert result[field] is None


def test_adjusted_total_mismatch():
    data = sample_receipt()
    data.update(tip="3.00", total="99.00")

    result = validate_receipt(data)

    assert result["needs_review"] is True


def test_legacy_receipt_compatibility():
    result = validate_receipt(sample_receipt())

    assert result["tip"] == "0.00"
    assert result["fees"] == "0.00"
    assert result["discount"] == "0.00"
    assert result["needs_review"] is False


def test_missing_subtotal_requires_review():
    data = sample_receipt()
    data["subtotal"] = ""

    assert validate_receipt(data)["needs_review"] is True


def test_missing_tax_requires_review():
    data = sample_receipt()
    data["tax"] = ""

    assert validate_receipt(data)["needs_review"] is True
