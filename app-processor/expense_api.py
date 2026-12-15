"""Authenticated SmartVault Business expense management."""

import csv
import io
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends
from fastapi.responses import Response


def safe_decimal(value):
    try:
        amount = Decimal(str(value))

        if not amount.is_finite() or amount < 0:
            return None

        return amount

    except (InvalidOperation, TypeError, ValueError):
        return None


def csv_safe(value):
    if value is None:
        return ""

    value = str(value)

    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value

    if value.startswith(("\t", "\r", "\n")):
        return "'" + value

    return value


def load_expenses(get_db, owner_id):
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                original_name,
                created_at,
                metadata -> 'receipt' AS receipt
            FROM assets
            WHERE owner_id = %s
              AND status = 'done'
              AND metadata -> 'receipt' -> 'is_receipt'
                  = 'true'::jsonb
            ORDER BY created_at DESC
            """,
            (owner_id,)
        ).fetchall()

    expenses = []

    for row in rows:
        receipt = row["receipt"]

        if not isinstance(receipt, dict):
            continue

        expenses.append({
            "asset_id": str(row["id"]),
            "filename": row["original_name"],
            "merchant": receipt.get("merchant"),
            "transaction_date": receipt.get("transaction_date"),
            "subtotal": receipt.get("subtotal"),
            "tax": receipt.get("tax"),
            "tip": receipt.get("tip"),
            "fees": receipt.get("fees"),
            "discount": receipt.get("discount"),
            "total": receipt.get("total"),
            "currency": receipt.get("currency"),
            "category": receipt.get("category", "Other"),
            "needs_review": receipt.get("needs_review", True),
            "validation_warnings": receipt.get(
                "validation_warnings", []
            ),
            "created_at": row["created_at"],
        })

    return expenses


def summarize_expenses(expenses):
    totals = defaultdict(Decimal)
    categories = defaultdict(Decimal)
    review_count = 0
    included_count = 0

    for expense in expenses:
        amount = safe_decimal(expense.get("total"))
        currency = expense.get("currency")

        if (
            expense.get("needs_review", True)
            or amount is None
            or not currency
        ):
            review_count += 1
            continue

        category = expense.get("category", "Other")

        totals[currency] += amount
        categories[(currency, category)] += amount
        included_count += 1

    return {
        "receipt_count": len(expenses),
        "included_count": included_count,
        "review_count": review_count,
        "totals": [
            {
                "currency": currency,
                "total": format(total, ".2f"),
            }
            for currency, total in sorted(totals.items())
        ],
        "categories": [
            {
                "currency": currency,
                "category": category,
                "total": format(total, ".2f"),
            }
            for (currency, category), total
            in sorted(categories.items())
        ],
    }


def create_expense_router(get_db, media_user):
    router = APIRouter(
        prefix="/business",
        tags=["SmartVault Business"]
    )

    @router.get("/expenses")
    def expenses(user=Depends(media_user)):
        return load_expenses(get_db, user["id"])

    @router.get("/summary")
    def summary(user=Depends(media_user)):
        records = load_expenses(get_db, user["id"])
        return summarize_expenses(records)

    @router.get("/categories")
    def categories(user=Depends(media_user)):
        records = load_expenses(get_db, user["id"])
        return summarize_expenses(records)["categories"]

    @router.get("/export.csv")
    def export_csv(user=Depends(media_user)):
        records = load_expenses(get_db, user["id"])

        output = io.StringIO(newline="")

        fields = [
            "asset_id",
            "filename",
            "merchant",
            "transaction_date",
            "subtotal",
            "tax",
            "tip",
            "fees",
            "discount",
            "total",
            "currency",
            "category",
            "needs_review",
        ]

        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()

        for record in records:
            writer.writerow({
                field: csv_safe(record.get(field))
                for field in fields
            })

        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition":
                    'attachment; filename="smartvault-expenses.csv"',
                "Cache-Control": "no-store",
            },
        )

    return router
