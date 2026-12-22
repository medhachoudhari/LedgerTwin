"""Client-Side DPDP Privacy Shield for LedgerTwin CSV statements.

Deterministically hashes sensitive PII columns (borrower name, PAN, phone,
email, address, account/customer IDs) using salted SHA-256 and masks PII tokens
inside free-text descriptions **before** uploading to LedgerTwin.

Numeric amounts, dates, transaction types, and loan terms are preserved
untouched so deterministic Decimal reconciliation math remains exact.

Usage:
    python backend/scripts/anonymize_statement.py statement.csv --salt my-secret-salt
    python backend/scripts/anonymize_statement.py raw.csv --salt s3cr3t --output safe.csv --summary summary.json
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any

DEFAULT_PII_COLUMNS: frozenset[str] = frozenset(
    {
        "name",
        "borrower_name",
        "customer_name",
        "applicant_name",
        "co_applicant_name",
        "full_name",
        "pan",
        "pan_number",
        "pan_no",
        "aadhaar",
        "aadhar",
        "aadhaar_number",
        "phone",
        "phone_number",
        "mobile",
        "mobile_number",
        "contact_number",
        "email",
        "email_id",
        "email_address",
        "address",
        "residential_address",
        "mailing_address",
        "account_number",
        "account_no",
        "account_id",
        "bank_account",
        "customer_id",
        "cust_id",
        "cif",
        "cif_id",
        "borrower_id",
        "gov_id",
        "tax_id",
    }
)

DESCRIPTION_COLUMNS: frozenset[str] = frozenset({"description", "narration", "remarks", "notes"})

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_PHONE_RE = re.compile(r"(?<![A-Za-z0-9])(?:\+91[\s-]?)?[6-9]\d{9}(?![A-Za-z0-9])|\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b")
_LABELED_ID_RE = re.compile(
    r"\b(?:A/?C|ACCT|ACCOUNT|CIF|CUST(?:OMER)?(?:\s*ID)?)\s*[:#-]?\s*([A-Za-z0-9]{5,20})\b",
    re.IGNORECASE,
)


def _normalize_col(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def hash_pii_value(value: str, salt: str) -> str:
    """Return a deterministic salted SHA-256 token for a non-empty PII string."""
    if not salt:
        raise ValueError("A non-empty --salt is required for deterministic DPDP PII hashing.")
    cleaned = value.strip()
    if not cleaned:
        return ""
    digest = hashlib.sha256(f"{salt}\x00{cleaned}".encode("utf-8")).hexdigest()
    return f"SHA256:{digest}"


def mask_description(text: str, salt: str) -> tuple[str, dict[str, int]]:
    """Mask emails, PANs, Aadhaar/12-digit IDs, phones, and labeled account IDs inside text."""
    if not salt:
        raise ValueError("A non-empty --salt is required for deterministic DPDP PII hashing.")
    if not text:
        return text, {"email": 0, "pan": 0, "aadhaar": 0, "phone": 0, "account_or_cif": 0}

    counts = {"email": 0, "pan": 0, "aadhaar": 0, "phone": 0, "account_or_cif": 0}

    def _tok(prefix: str, raw: str, key: str) -> str:
        counts[key] += 1
        short_hash = hashlib.sha256(f"{salt}\x00{raw.strip()}".encode("utf-8")).hexdigest()[:12]
        return f"[{prefix}:{short_hash}]"

    masked = _EMAIL_RE.sub(lambda m: _tok("EMAIL", m.group(0), "email"), text)
    masked = _PAN_RE.sub(lambda m: _tok("PAN", m.group(0), "pan"), masked)
    masked = _LABELED_ID_RE.sub(lambda m: _tok("ACCT", m.group(1), "account_or_cif"), masked)
    masked = _AADHAAR_RE.sub(lambda m: _tok("ID", m.group(0), "aadhaar"), masked)
    masked = _PHONE_RE.sub(lambda m: _tok("PHONE", m.group(0), "phone"), masked)
    return masked, counts


def anonymize_csv_file(
    input_path: Path,
    *,
    salt: str,
    output_path: Path | None = None,
    summary_path: Path | None = None,
    extra_pii_columns: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Anonymize PII columns & description tokens in ``input_path`` and write CSV + summary JSON.

    Never logs or writes raw PII values to the summary JSON.
    """
    if not salt or not salt.strip():
        raise ValueError("A non-empty --salt is required for deterministic DPDP PII hashing.")
    if not input_path.exists():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")

    resolved_out = output_path or input_path.with_name(f"{input_path.stem}_anonymized.csv")
    resolved_summary = summary_path or resolved_out.with_name(f"{resolved_out.stem}_summary.json")

    extra_norm = {_normalize_col(c) for c in extra_pii_columns if c.strip()}
    pii_set = DEFAULT_PII_COLUMNS | extra_norm

    with input_path.open("r", newline="", encoding="utf-8-sig") as src:
        reader = csv.DictReader(src)
        if not reader.fieldnames:
            raise ValueError("Input CSV has no header row.")
        fieldnames = list(reader.fieldnames)
        rows = list(reader)

    hashed_columns = [col for col in fieldnames if _normalize_col(col) in pii_set]
    desc_columns = [col for col in fieldnames if _normalize_col(col) in DESCRIPTION_COLUMNS and col not in hashed_columns]
    preserved_columns = [col for col in fieldnames if col not in hashed_columns]

    mask_totals = {"email": 0, "pan": 0, "aadhaar": 0, "phone": 0, "account_or_cif": 0}
    out_rows: list[dict[str, str]] = []

    for row in rows:
        new_row = dict(row)
        for col in hashed_columns:
            val = new_row.get(col) or ""
            new_row[col] = hash_pii_value(val, salt) if val.strip() else ""
        for col in desc_columns:
            val = new_row.get(col) or ""
            if val:
                masked_val, counts = mask_description(val, salt)
                new_row[col] = masked_val
                for k, v in counts.items():
                    mask_totals[k] += v
        out_rows.append(new_row)

    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    with resolved_out.open("w", newline="", encoding="utf-8") as dst:
        writer = csv.DictWriter(dst, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(out_rows)

    summary = {
        "dpdp_shield_version": "1.0.0",
        "input_filename": input_path.name,
        "output_filename": resolved_out.name,
        "total_rows": len(out_rows),
        "hashed_columns": hashed_columns,
        "description_columns_masked": desc_columns,
        "preserved_columns": preserved_columns,
        "description_mask_counts": mask_totals,
        "raw_pii_logged": False,
    }
    resolved_summary.parent.mkdir(parents=True, exist_ok=True)
    resolved_summary.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Client-side DPDP privacy shield: deterministically hash PII in lender CSVs before upload."
    )
    parser.add_argument("input_csv", type=Path, help="Path to the raw lender statement CSV.")
    parser.add_argument("--salt", required=True, help="User-supplied salt for salted SHA-256 hashing.")
    parser.add_argument("--output", type=Path, default=None, help="Output anonymized CSV path.")
    parser.add_argument("--summary", type=Path, default=None, help="Output summary JSON path.")
    parser.add_argument(
        "--pii-columns",
        nargs="*",
        default=(),
        help="Additional column names to treat as sensitive PII.",
    )
    args = parser.parse_args()

    summary = anonymize_csv_file(
        args.input_csv,
        salt=args.salt,
        output_path=args.output,
        summary_path=args.summary,
        extra_pii_columns=tuple(args.pii_columns),
    )
    print(
        f"Anonymized {summary['total_rows']} rows -> {summary['output_filename']} "
        f"(hashed columns: {', '.join(summary['hashed_columns']) or 'none'})"
    )


if __name__ == "__main__":
    main()
