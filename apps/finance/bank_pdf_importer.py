import hashlib
import io
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import pdfplumber
from sqlalchemy import text

from core.config import DOCUMENT_ROOT
from core.database import engine, init_db
from apps.finance.categoriser import categorise_transaction


MONTHS = {
    "jan": "01",
    "feb": "02",
    "mar": "03",
    "apr": "04",
    "may": "05",
    "jun": "06",
    "jul": "07",
    "aug": "08",
    "sep": "09",
    "sept": "09",
    "oct": "10",
    "nov": "11",
    "dec": "12",
}


INCOME_KEYWORDS = [
    "salary",
    "payroll",
    "wages",
    "interest",
    "dividend",
    "deposit",
    "credit",
    "refund",
    "transfer from",
    "pension",
    "super",
]

TRANSFER_KEYWORDS = [
    "transfer",
    "tfr",
    "internet transfer",
    "osko",
    "payid",
]

EXPENSE_KEYWORDS = [
    "payment",
    "withdrawal",
    "debit",
    "direct debit",
    "bpay",
    "eftpos",
    "visa",
    "mastercard",
]


def ensure_bank_columns():
    init_db()

    with engine.begin() as conn:
        conn.execute(text("""
            ALTER TABLE finance_transactions
            ADD COLUMN IF NOT EXISTS account_name TEXT;
        """))

        conn.execute(text("""
            ALTER TABLE finance_transactions
            ADD COLUMN IF NOT EXISTS account_type TEXT;
        """))

        conn.execute(text("""
            ALTER TABLE finance_transactions
            ADD COLUMN IF NOT EXISTS flow_type TEXT;
        """))

        conn.execute(text("""
            UPDATE finance_transactions
            SET flow_type = CASE
                WHEN amount > 0 THEN 'expense'
                WHEN amount < 0 THEN 'payment_or_refund'
                ELSE 'unknown'
            END
            WHERE flow_type IS NULL;
        """))


def save_bank_pdf_to_nas(uploaded_file, statement_end_date, account_name: str) -> str:
    root = Path(DOCUMENT_ROOT)
    statement_end_date = pd.to_datetime(statement_end_date).date()
    year = statement_end_date.year

    safe_account = re.sub(r"[^A-Za-z0-9_-]+", "_", account_name.strip()) or "bank_account"
    target_dir = root / "bank_statements" / safe_account / str(year)
    target_dir.mkdir(parents=True, exist_ok=True)

    safe_name = uploaded_file.name.replace("/", "_").replace("\\", "_")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    target_path = target_dir / f"{timestamp}_{safe_name}"

    with open(target_path, "wb") as f:
        f.write(uploaded_file.getvalue())

    return str(target_path)


def extract_pdf_text_lines(pdf_bytes: bytes) -> list[str]:
    lines = []

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            for line in text.splitlines():
                clean_line = " ".join(line.split())
                if clean_line:
                    lines.append(clean_line)

    return lines


def line_starts_with_date(line: str) -> bool:
    month_words = "|".join(MONTHS.keys())

    patterns = [
        rf"^\d{{1,2}}\s*(?:{month_words})\b",
        r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
    ]

    return any(re.search(pattern, line, re.IGNORECASE) for pattern in patterns)


def combine_multiline_transactions(lines: list[str]) -> list[str]:
    """
    PDF statements often wrap descriptions onto the next line.
    This joins continuation lines to the previous dated transaction line.
    """
    combined = []
    current = ""

    for line in lines:
        if line_starts_with_date(line):
            if current:
                combined.append(current)
            current = line
        else:
            if current:
                current = current + " " + line

    if current:
        combined.append(current)

    return combined


def parse_money_text(text: str):
    if text is None:
        return None

    raw = str(text).strip()
    lower = raw.lower()

    negative = False

    if "(" in raw and ")" in raw:
        negative = True

    if "dr" in lower or "debit" in lower:
        negative = True

    raw = (
        raw.replace("$", "")
        .replace(",", "")
        .replace("AUD", "")
        .replace("aud", "")
        .replace("CR", "")
        .replace("cr", "")
        .replace("DR", "")
        .replace("dr", "")
        .replace("(", "")
        .replace(")", "")
        .strip()
    )

    try:
        value = float(raw)
    except ValueError:
        return None

    if negative:
        value = -value

    return round(value, 2)


def extract_money_values(line: str) -> list[float]:
    """
    Extract money values from a transaction line.
    Supports $1,234.56, 1,234.56, 123.45, 123.45 CR, 123.45 DR.
    """
    money_texts = re.findall(
        r"\(?\$?\d[\d,]*\.\d{2}\)?\s*(?:CR|DR|cr|dr)?",
        line,
    )

    values = []

    for money_text in money_texts:
        value = parse_money_text(money_text)
        if value is not None:
            values.append(value)

    return values


def parse_date_from_line(line: str, statement_end_date):
    statement_end_date = pd.to_datetime(statement_end_date).date()
    statement_year = statement_end_date.year

    month_words = "|".join(MONTHS.keys())

    month_match = re.search(
        rf"^(?P<day>\d{{1,2}})\s*(?P<month>{month_words})\b",
        line,
        re.IGNORECASE,
    )

    if month_match:
        day = int(month_match.group("day"))
        month = MONTHS[month_match.group("month").lower()]

        candidate = pd.to_datetime(
            f"{statement_year}-{month}-{day:02d}",
            errors="coerce",
        )

        if pd.isna(candidate):
            return None

        candidate_date = candidate.date()

        # If statement ends in Jan 2026, Dec transactions are usually 2025.
        if candidate_date > statement_end_date:
            candidate = pd.to_datetime(
                f"{statement_year - 1}-{month}-{day:02d}",
                errors="coerce",
            )

        if pd.isna(candidate):
            return None

        return candidate.date()

    full_date_match = re.search(
        r"^(?P<date>\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b",
        line,
    )

    if full_date_match:
        candidate = pd.to_datetime(
            full_date_match.group("date"),
            dayfirst=True,
            errors="coerce",
        )

        if pd.isna(candidate):
            return None

        return candidate.date()

    return None


def remove_date_and_amounts_from_description(line: str) -> str:
    month_words = "|".join(MONTHS.keys())

    line = re.sub(
        rf"^\d{{1,2}}\s*(?:{month_words})\b\s*",
        "",
        line,
        flags=re.IGNORECASE,
    )

    line = re.sub(
        r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b\s*",
        "",
        line,
    )

    line = re.sub(
        r"\(?\$?\d[\d,]*\.\d{2}\)?\s*(?:CR|DR|cr|dr)?",
        "",
        line,
    )

    line = " ".join(line.split())
    return line.strip()


def infer_flow_type(description: str, amount: float, balance_delta=None):
    desc = (description or "").lower()

    if balance_delta is not None:
        if balance_delta > 0:
            return "income"
        if balance_delta < 0:
            return "expense"

    if amount < 0:
        return "expense"

    if any(keyword in desc for keyword in INCOME_KEYWORDS):
        return "income"

    if any(keyword in desc for keyword in TRANSFER_KEYWORDS):
        return "transfer"

    if any(keyword in desc for keyword in EXPENSE_KEYWORDS):
        return "expense"

    return "unknown"


def parse_bank_pdf_transaction_lines(
    lines: list[str],
    statement_end_date,
    amount_format: str,
    rows_order: str,
) -> pd.DataFrame:
    """
    amount_format:
        "transaction_only"          -> last money value is transaction amount
        "transaction_plus_balance"  -> second-last is transaction amount, last is balance

    rows_order:
        "oldest_first"
        "newest_first"
    """

    candidate_lines = combine_multiline_transactions(lines)
    records = []

    for line in candidate_lines:
        transaction_date = parse_date_from_line(line, statement_end_date)

        if transaction_date is None:
            continue

        money_values = extract_money_values(line)

        if not money_values:
            continue

        balance = None

        if amount_format == "transaction_plus_balance":
            if len(money_values) < 2:
                continue

            transaction_amount = abs(float(money_values[-2]))
            balance = float(money_values[-1])

        else:
            transaction_amount = abs(float(money_values[-1]))

        description = remove_date_and_amounts_from_description(line)

        if not description:
            continue

        lower_desc = description.lower()

        if any(skip in lower_desc for skip in [
            "opening balance",
            "closing balance",
            "available balance",
            "statement period",
            "account number",
            "page ",
        ]):
            continue

        records.append({
            "transaction_date": transaction_date,
            "description": description,
            "amount": transaction_amount,
            "balance": balance,
            "raw_line": line,
        })

    df = pd.DataFrame(records)

    if df.empty:
        return df

    df["flow_type"] = "unknown"

    if amount_format == "transaction_plus_balance" and df["balance"].notna().sum() >= 2:
        # Infer direction from balance movement.
        if rows_order == "oldest_first":
            df = df.sort_values(["transaction_date"]).reset_index(drop=True)
            df["balance_delta"] = df["balance"].diff()
        else:
            # If newest first, compare current balance against the next older balance.
            df = df.sort_values(["transaction_date"], ascending=False).reset_index(drop=True)
            df["balance_delta"] = df["balance"] - df["balance"].shift(-1)

        for idx, row in df.iterrows():
            delta = row.get("balance_delta")

            if pd.notna(delta):
                # Only trust if delta roughly matches transaction amount.
                if abs(abs(float(delta)) - float(row["amount"])) <= 0.05:
                    df.at[idx, "flow_type"] = infer_flow_type(
                        row["description"],
                        row["amount"],
                        balance_delta=float(delta),
                    )
                else:
                    df.at[idx, "flow_type"] = infer_flow_type(
                        row["description"],
                        row["amount"],
                    )
            else:
                df.at[idx, "flow_type"] = infer_flow_type(
                    row["description"],
                    row["amount"],
                )

        df = df.sort_values(["transaction_date"]).reset_index(drop=True)

    else:
        for idx, row in df.iterrows():
            df.at[idx, "flow_type"] = infer_flow_type(
                row["description"],
                row["amount"],
            )

    df["category"] = df.apply(
        lambda row: "Income"
        if row["flow_type"] == "income"
        else (
            "Transfer"
            if row["flow_type"] == "transfer"
            else categorise_transaction(row["description"])
        ),
        axis=1,
    )

    return df


def make_unique_hash(account_name, transaction_date, description, amount, flow_type):
    raw = f"{account_name}|{transaction_date}|{description}|{amount}|{flow_type}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def extract_bank_transactions_from_pdf(
    uploaded_file,
    statement_end_date,
    account_name: str,
    amount_format: str,
    rows_order: str,
):
    pdf_bytes = uploaded_file.getvalue()

    saved_path = save_bank_pdf_to_nas(
        uploaded_file,
        statement_end_date,
        account_name,
    )

    lines = extract_pdf_text_lines(pdf_bytes)

    transactions = parse_bank_pdf_transaction_lines(
        lines=lines,
        statement_end_date=statement_end_date,
        amount_format=amount_format,
        rows_order=rows_order,
    )

    transactions["account_name"] = account_name
    transactions["account_type"] = "saving"
    transactions["source_file"] = saved_path

    return saved_path, lines, transactions


def import_bank_transactions(transactions: pd.DataFrame, source_file: str):
    ensure_bank_columns()

    if transactions is None or transactions.empty:
        return 0, 0

    required_columns = [
        "transaction_date",
        "description",
        "amount",
        "category",
        "flow_type",
        "account_name",
        "account_type",
    ]

    for col in required_columns:
        if col not in transactions.columns:
            raise ValueError(f"Missing required column: {col}")

    imported_count = 0
    skipped_count = 0

    with engine.begin() as conn:
        for _, row in transactions.iterrows():
            transaction_date = row["transaction_date"]
            description = str(row["description"]).strip()
            amount = round(float(row["amount"]), 2)
            category = str(row["category"]).strip()
            flow_type = str(row["flow_type"]).strip()
            account_name = str(row["account_name"]).strip()
            account_type = str(row["account_type"]).strip()

            unique_hash = make_unique_hash(
                account_name,
                transaction_date,
                description,
                amount,
                flow_type,
            )

            result = conn.execute(
                text("""
                    INSERT INTO finance_transactions
                    (
                        transaction_date,
                        description,
                        amount,
                        category,
                        source_file,
                        unique_hash,
                        account_name,
                        account_type,
                        flow_type
                    )
                    VALUES
                    (
                        :transaction_date,
                        :description,
                        :amount,
                        :category,
                        :source_file,
                        :unique_hash,
                        :account_name,
                        :account_type,
                        :flow_type
                    )
                    ON CONFLICT (unique_hash) DO NOTHING
                """),
                {
                    "transaction_date": transaction_date,
                    "description": description,
                    "amount": amount,
                    "category": category,
                    "source_file": source_file,
                    "unique_hash": unique_hash,
                    "account_name": account_name,
                    "account_type": account_type,
                    "flow_type": flow_type,
                },
            )

            if result.rowcount == 1:
                imported_count += 1
            else:
                skipped_count += 1

    return imported_count, skipped_count
