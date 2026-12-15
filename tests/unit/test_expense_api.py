import sys
import csv
import io
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2] / "app-processor")
)

from expense_api import (
    safe_decimal,
    csv_safe,
    summarize_expenses,
    load_expenses,
    create_expense_router,
)


def make_expense(
    total="48.60",
    currency="USD",
    category="Office Supplies",
    needs_review=False,
):
    return {
        "total": total,
        "currency": currency,
        "category": category,
        "needs_review": needs_review,
    }


def make_row(merchant="Target"):
    return {
        "id": "receipt-1",
        "original_name": "receipt.png",
        "created_at": "2026-12-14T12:00:00Z",
        "receipt": {
            "is_receipt": True,
            "merchant": merchant,
            "transaction_date": "2026-12-14",
            "subtotal": "45.00",
            "tax": "3.60",
            "total": "48.60",
            "currency": "USD",
            "category": "Office Supplies",
            "needs_review": False,
        },
    }


def make_db(rows):
    get_db = MagicMock()
    conn = get_db.return_value.__enter__.return_value
    conn.execute.return_value.fetchall.return_value = rows
    return get_db, conn


def make_client(get_db):
    app = FastAPI()

    def media_user(request: Request):
        token = request.headers.get("Authorization")

        if token == "Bearer user-a":
            return {"id": "user-a"}

        if token == "Bearer user-b":
            return {"id": "user-b"}

        raise HTTPException(status_code=401)

    app.include_router(
        create_expense_router(get_db, media_user)
    )

    return TestClient(app)


def test_empty_summary():
    result = summarize_expenses([])
    assert result["receipt_count"] == 0
    assert result["totals"] == []


def test_exact_decimal_arithmetic():
    result = summarize_expenses([
        make_expense("0.10"),
        make_expense("0.20"),
    ])

    assert result["totals"][0]["total"] == "0.30"


def test_multiple_currencies():
    result = summarize_expenses([
        make_expense("20.00", "USD"),
        make_expense("30.00", "EUR"),
    ])

    totals = {
        row["currency"]: row["total"]
        for row in result["totals"]
    }

    assert totals == {
        "USD": "20.00",
        "EUR": "30.00",
    }


def test_category_aggregation():
    result = summarize_expenses([
        make_expense("10.00"),
        make_expense("15.00"),
        make_expense("20.00", category="Equipment"),
    ])

    totals = {
        row["category"]: row["total"]
        for row in result["categories"]
    }

    assert totals["Office Supplies"] == "25.00"
    assert totals["Equipment"] == "20.00"


def test_review_exclusion():
    result = summarize_expenses([
        make_expense("20.00"),
        make_expense("100.00", needs_review=True),
    ])

    assert result["receipt_count"] == 2
    assert result["included_count"] == 1
    assert result["review_count"] == 1
    assert result["totals"][0]["total"] == "20.00"


@pytest.mark.parametrize("value", [
    None, "NaN", "Infinity", "-10.00", "invalid"
])
def test_invalid_amounts(value):
    assert safe_decimal(value) is None


@pytest.mark.parametrize("value", [
    "=1+1", "+1", "-1", "@SUM(1)", "\tvalue",
    "\rvalue", "\nvalue", "  =1+1"
])
def test_csv_formula_protection(value):
    assert csv_safe(value).startswith("'")


def test_normal_csv_value():
    assert csv_safe("Target") == "Target"
    assert csv_safe(None) == ""


def test_owner_parameter():
    get_db, conn = make_db([make_row()])

    result = load_expenses(get_db, "user-a")

    query, params = conn.execute.call_args.args

    assert "WHERE owner_id = %s" in query
    assert params == ("user-a",)
    assert result[0]["merchant"] == "Target"


@pytest.mark.parametrize("endpoint", [
    "/business/expenses",
    "/business/summary",
    "/business/categories",
    "/business/export.csv",
])
def test_anonymous_access_rejected(endpoint):
    get_db, conn = make_db([])
    client = make_client(get_db)

    response = client.get(endpoint)

    assert response.status_code == 401
    conn.execute.assert_not_called()


def test_authenticated_expenses():
    get_db, conn = make_db([make_row()])
    client = make_client(get_db)

    response = client.get(
        "/business/expenses",
        headers={"Authorization": "Bearer user-a"},
    )

    assert response.status_code == 200
    assert response.json()[0]["merchant"] == "Target"


def test_authenticated_summary():
    get_db, conn = make_db([make_row()])
    client = make_client(get_db)

    response = client.get(
        "/business/summary",
        headers={"Authorization": "Bearer user-a"},
    )

    assert response.status_code == 200
    assert response.json()["totals"][0]["total"] == "48.60"


def test_authenticated_categories():
    get_db, conn = make_db([make_row()])
    client = make_client(get_db)

    response = client.get(
        "/business/categories",
        headers={"Authorization": "Bearer user-a"},
    )

    assert response.status_code == 200
    assert response.json()[0]["category"] == "Office Supplies"


def test_user_specific_database_queries():
    get_db, conn = make_db([])

    def execute(query, params):
        result = MagicMock()
        result.fetchall.return_value = (
            [make_row("User A Merchant")]
            if params == ("user-a",)
            else [make_row("User B Merchant")]
        )
        return result

    conn.execute.side_effect = execute
    client = make_client(get_db)

    for user, merchant in [
        ("user-a", "User A Merchant"),
        ("user-b", "User B Merchant"),
    ]:
        response = client.get(
            "/business/expenses",
            headers={"Authorization": f"Bearer {user}"},
        )

        assert response.status_code == 200
        assert response.json()[0]["merchant"] == merchant


def test_csv_export():
    get_db, conn = make_db([make_row("=1+1")])
    client = make_client(get_db)

    response = client.get(
        "/business/export.csv",
        headers={"Authorization": "Bearer user-a"},
    )

    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"

    rows = list(csv.DictReader(io.StringIO(response.text)))

    assert rows[0]["merchant"] == "'=1+1"
    assert rows[0]["total"] == "48.60"

def test_adjustment_fields_in_api_and_csv():
    row = make_row("Bean & Brew Cafe")

    row["receipt"].update({
        "subtotal": "21.45",
        "tax": "1.77",
        "tip": "3.00",
        "fees": "0.00",
        "discount": "0.00",
        "total": "26.22",
    })

    get_db, _ = make_db([row])
    client = make_client(get_db)

    headers = {"Authorization": "Bearer user-a"}

    response = client.get(
        "/business/expenses", headers=headers
    )

    assert response.status_code == 200

    expense = response.json()[0]

    assert expense["tip"] == "3.00"
    assert expense["fees"] == "0.00"
    assert expense["discount"] == "0.00"
    assert expense["total"] == "26.22"

    response = client.get(
        "/business/summary", headers=headers
    )

    assert response.json()["totals"][0]["total"] == "26.22"

    response = client.get(
        "/business/export.csv", headers=headers
    )

    assert response.status_code == 200

    exported = list(
        csv.DictReader(io.StringIO(response.text))
    )[0]

    assert exported["tip"] == "3.00"
    assert exported["fees"] == "0.00"
    assert exported["discount"] == "0.00"


def test_legacy_adjustments_remain_unknown():
    get_db, _ = make_db([make_row()])

    expense = load_expenses(get_db, "user-a")[0]

    assert expense["tip"] is None
    assert expense["fees"] is None
    assert expense["discount"] is None
