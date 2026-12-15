"""Business ownership integration test for isolated local Docker only."""

import csv
import io
import json
import subprocess
import uuid

import requests
import test_admin_smoke as auth

BASE = "http://127.0.0.1:8010"
APP = "smartvault-audit-app-processor-1"
DB = "smartvault-audit-postgres-db-1"

auth.BASE = BASE


def run(*args):
    return subprocess.check_output(
        args, text=True
    ).strip()


def sql(statement):
    return run(
        "docker", "exec", DB,
        "psql", "-v", "ON_ERROR_STOP=1",
        "-U", "asset_app",
        "-d", "smartvault",
        "-Atqc", statement
    )


def seed_receipt(email, merchant, total):
    asset_id = str(uuid.uuid4())

    metadata = json.dumps({
        "synthetic_test": True,
        "receipt": {
            "is_receipt": True,
            "merchant": merchant,
            "transaction_date": "2026-12-14",
            "subtotal": total,
            "tax": "0.00",
            "total": total,
            "currency": "USD",
            "category": "Equipment",
            "needs_review": False,
            "validation_warnings": []
        }
    })

    sql(f"""
        INSERT INTO assets (
            id, original_name, media_type,
            storage_uri, size_bytes,
            status, metadata, owner_id
        )
        VALUES (
            '{asset_id}',
            'synthetic-{asset_id}.png',
            'image/png',
            'local://synthetic-{asset_id}.png',
            1024,
            'done',
            '{metadata}'::jsonb,
            (SELECT id FROM users WHERE email='{email}')
        )
    """)

    return asset_id


def main():
    assert run(
        "docker", "exec", APP,
        "printenv", "ENV_MODE"
    ) == "local"

    assert run(
        "docker", "exec", APP,
        "printenv", "AUTH_MAIL_MODE"
    ) == "simulation"

    assert "127.0.0.1:8010" in run(
        "docker", "port", APP, "8000"
    )

    endpoints = [
        "/business/expenses",
        "/business/summary",
        "/business/categories",
        "/business/export.csv",
    ]

    for endpoint in endpoints:
        response = requests.get(BASE + endpoint, timeout=15)
        assert response.status_code == 401
        print("PASS: Anonymous denied", endpoint)

    a, email_a, ah = auth.create_account("BusinessA")
    b, email_b, bh = auth.create_account("BusinessB")

    aid = seed_receipt(email_a, "Synthetic Merchant A", "48.60")
    bid = seed_receipt(email_b, "Synthetic Merchant B", "25.00")

    try:
        for session, own, other, total in (
            (a, aid, bid, "48.60"),
            (b, bid, aid, "25.00"),
        ):
            response = session.get(
                BASE + "/business/expenses", timeout=15
            )

            assert response.status_code == 200

            ids = {
                row["asset_id"]
                for row in response.json()
            }

            assert ids == {own}
            assert other not in ids

            print("PASS: Expense ownership isolation")

            response = session.get(
                BASE + "/business/summary", timeout=15
            )

            assert response.status_code == 200

            summary = response.json()

            assert summary["receipt_count"] == 1
            assert summary["totals"] == [
                {"currency": "USD", "total": total}
            ]

            print("PASS: Owner-specific spending totals")

            response = session.get(
                BASE + "/business/categories", timeout=15
            )

            assert response.status_code == 200
            assert response.json() == [{
                "currency": "USD",
                "category": "Equipment",
                "total": total,
            }]

            print("PASS: Owner-specific categories")

            response = session.get(
                BASE + "/business/export.csv", timeout=15
            )

            assert response.status_code == 200

            rows = list(csv.DictReader(
                io.StringIO(response.text)
            ))

            assert len(rows) == 1
            assert rows[0]["asset_id"] == own
            assert rows[0]["total"] == total
            assert other not in response.text

            print("PASS: Owner-specific CSV export")

        auth.expect(
            auth.post(a, "/auth/logout", h=ah),
            200, "Business A logout"
        )

        auth.expect(
            auth.post(b, "/auth/logout", h=bh),
            200, "Business B logout"
        )

        for session in (a, b):
            for endpoint in endpoints:
                assert session.get(
                    BASE + endpoint, timeout=15
                ).status_code == 401

        print("PASS: Logged-out Business requests denied")

        print("ALL BUSINESS ISOLATION CHECKS PASSED")

    finally:
        sql(f"""
            DELETE FROM assets
            WHERE id IN ('{aid}', '{bid}')
              AND metadata->>'synthetic_test' = 'true'
        """)


if __name__ == "__main__":
    main()
