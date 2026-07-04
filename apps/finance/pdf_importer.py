import io
import re
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd
import pdfplumber

from core.config import DOCUMENT_ROOT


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


def save_pdf_to_nas(uploaded_file, statement_year: int) -> str:
    """
    Save the original uploaded PDF to NAS.
    """
    root = Path(DOCUMENT_ROOT)
    target_dir = root / "statements" / str(statement_year)
    target_dir.mkdir(parents=True, exist_ok=True)

    safe_name = uploaded_file.name.replace("/", "_").replace("\\", "_")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target_path = target_dir / f"{timestamp}_{safe_name}"

    with open(target_path, "wb") as f:
        f.write(uploaded_file.getvalue())

    return str(target_path)


def extract_pdf_text_lines(pdf_bytes: bytes) -> list[str]:
    """
    Extract text lines from a digital PDF.
    This will not work well for scanned image PDFs.
    """
    lines = []

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            for line in text.splitlines():
                clean_line = " ".join(line.split())
                if clean_line:
                    lines.append(clean_line)

    return lines


def parse_amount(amount_text: str) -> float:
    """
    Convert amount text into number.

    Supports:
    31.84
    $31.84
    1,234.56
    (31.84)
    31.84 CR
    3184  -> 31.84  useful when PDF extraction removes decimal point
    """
    if amount_text is None:
        return 0.0

    text = str(amount_text).strip().lower()

    is_credit = False

    if "cr" in text or "credit" in text:
        is_credit = True

    if text.startswith("(") and text.endswith(")"):
        is_credit = True
        text = text[1:-1]

    text = (
        text.replace("$", "")
        .replace(",", "")
        .replace("aud", "")
        .replace("cr", "")
        .replace("credit", "")
        .strip()
    )

    # If PDF extraction gives 3184 instead of 31.84
    if re.fullmatch(r"\d{3,}", text):
        amount = float(text) / 100
    else:
        try:
            amount = float(text)
        except ValueError:
            amount = 0.0

    # In this app:
    # spending = positive
    # payment/refund/credit = negative
    if is_credit:
        amount = amount * -1

    return round(amount, 2)


## replacement start
def extract_transactions_from_pdf(uploaded_file, statement_end_date):
    """
    Main function used by Streamlit page.
    """
    pdf_bytes = uploaded_file.getvalue()

    statement_end_date = pd.to_datetime(statement_end_date).date()
    statement_year = statement_end_date.year

    saved_path = save_pdf_to_nas(uploaded_file, statement_year)
    lines = extract_pdf_text_lines(pdf_bytes)
    transactions = parse_pdf_transaction_lines(lines, statement_end_date)

    return saved_path, lines, transactions
## replalcment end
def extract_transactions_from_pdf(uploaded_file, statement_year: int):
    """
    Main function used by Streamlit page.
    """
    pdf_bytes = uploaded_file.getvalue()

    saved_path = save_pdf_to_nas(uploaded_file, statement_year)
    lines = extract_pdf_text_lines(pdf_bytes)
    transactions = parse_pdf_transaction_lines(lines, statement_year)

    return saved_path, lines, transactions
