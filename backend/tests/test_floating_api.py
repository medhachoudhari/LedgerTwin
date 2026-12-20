"""Benchmark CSV import and floating-ledger API. All benchmark values here are SYNTHETIC test data."""

import io

GOOD = (
    "benchmark_name,effective_date,rate_percent,source_reference,notes\n"
    "TEST,2025-01-01,6.50,SYNTHETIC-TEST row 1,\n"
    "TEST,2025-04-01,6.25,SYNTHETIC-TEST row 2,synthetic\n"
)

REQ = {
    "contract_ref": "SYN-API-1", "principal": "100000", "disbursement_date": "2025-01-01",
    "first_payment_date": "2025-02-01", "tenure_months": 12, "benchmark_name": "TEST", "spread": "0.03",
    "day_count": "ACT_365", "reset_frequency_months": 3, "first_reset_date": "2025-04-01",
    "reference_lag_days": 0, "reset_effect": "RECALC_EMI", "rounding_mode": "ROUND_HALF_UP",
    "monetary_precision": 2,
}


def upload(client, text, name="bm.csv"):
    return client.post("/api/v1/benchmarks/import", files={"file": (name, io.BytesIO(text.encode()), "text/csv")})


def test_import_and_history_preserve_source_and_row(client):
    r = upload(client, GOOD)
    assert r.status_code == 201 and r.json()["inserted"] == 2
    h = client.get("/api/v1/benchmarks/TEST/history").json()
    assert [p["rate_percent"] for p in h["points"]] == ["6.50", "6.25"]
    assert h["points"][1]["source_row_number"] == 3 and h["points"][1]["source_filename"] == "bm.csv"
    assert h["changes"][0]["change_percent_points"] == "-0.25"
    assert client.get("/api/v1/benchmarks").json()["benchmarks"][0]["points"] == 2


def test_rows_without_source_reference_are_rejected_and_nothing_is_loaded(client):
    bad = GOOD + "TEST,2025-07-01,6.00,,\n"
    r = upload(client, bad)
    assert r.status_code == 422 and r.json()["error_code"] == "BENCHMARK_FILE_REJECTED"
    assert client.get("/api/v1/benchmarks").json()["benchmarks"] == []


def test_missing_required_column_rejected(client):
    r = upload(client, "benchmark_name,effective_date,rate_percent\nTEST,2025-01-01,6.5\n")
    assert r.status_code == 422 and "source_reference" in r.json()["details"]["missing_columns"]


def test_reimport_is_idempotent_and_conflicts_never_overwrite(client):
    upload(client, GOOD)
    again = upload(client, GOOD).json()
    assert again["inserted"] == 0 and again["duplicates_skipped"] == 2
    conflict = upload(client, "benchmark_name,effective_date,rate_percent,source_reference\nTEST,2025-01-01,7.00,SYNTHETIC-TEST x\n")
    assert conflict.status_code == 422
    assert client.get("/api/v1/benchmarks/TEST/history").json()["points"][0]["rate_percent"] == "6.50"


def test_floating_calculate_end_to_end_and_reproducible(client):
    upload(client, GOOD)
    a = client.post("/api/v1/floating-ledger/calculate", json=REQ)
    assert a.status_code == 200
    body = a.json()
    assert body["cleared"] and body["instalments"] == 12 and body["rows"][-1]["closing_balance"] == "0.00"
    assert body["rows"][3]["rate_at_period_start"] == "0.0925"
    assert [p["rate_percent"] for p in body["benchmark_points_used"]] == ["6.50", "6.25"]
    assert body["rows"][3]["segments"][0]["benchmark_source_reference"] == "SYNTHETIC-TEST row 2"
    b = client.post("/api/v1/floating-ledger/calculate", json=REQ).json()
    assert a.json()["calculation_fingerprint"] == b["calculation_fingerprint"]


def test_calculate_without_history_is_a_clear_error(client):
    r = client.post("/api/v1/floating-ledger/calculate", json=REQ)
    assert r.status_code == 422 and r.json()["error_code"] == "BENCHMARK_DATA_MISSING"


def test_numeric_json_amounts_and_unknown_fields_are_refused(client):
    upload(client, GOOD)
    assert client.post("/api/v1/floating-ledger/calculate", json={**REQ, "principal": 100000.0}).status_code == 422
    assert client.post("/api/v1/floating-ledger/calculate", json={**REQ, "statement_balance": "1"}).status_code == 422


def test_unknown_benchmark_history_404(client):
    assert client.get("/api/v1/benchmarks/NOPE/history").status_code == 404
