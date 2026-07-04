import base64
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from sqlalchemy import text

from core.database import engine, init_db


SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

APP_DIR = Path(__file__).resolve().parents[2]
SECRETS_DIR = APP_DIR / "secrets"
CREDENTIALS_FILE = SECRETS_DIR / "gmail_credentials.json"
TOKEN_FILE = SECRETS_DIR / "gmail_token.json"


def get_gmail_service():
    creds = None

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())

    if not creds or not creds.valid:
        if not CREDENTIALS_FILE.exists():
            raise FileNotFoundError(
                f"Missing Gmail credential file: {CREDENTIALS_FILE}"
            )

        flow = InstalledAppFlow.from_client_secrets_file(
            str(CREDENTIALS_FILE),
            SCOPES,
        )

        # Use fixed port 8080.
        # If you run OAuth from your Mac, use SSH tunnel:
        # ssh -L 8080:localhost:8080 ywong@aihub.local
        creds = flow.run_local_server(
            port=8080,
            open_browser=False,
        )

        TOKEN_FILE.write_text(creds.to_json())
        TOKEN_FILE.chmod(0o600)

    return build("gmail", "v1", credentials=creds)


def decode_base64url(data):
    if not data:
        return ""

    padding = "=" * (-len(data) % 4)
    decoded = base64.urlsafe_b64decode(data + padding)
    return decoded.decode("utf-8", errors="ignore")


def html_to_text(html):
    soup = BeautifulSoup(html, "lxml")
    return soup.get_text("\n")


def extract_message_body(payload):
    body_parts = []

    def walk(part):
        mime_type = part.get("mimeType", "")
        body = part.get("body", {})
        data = body.get("data")

        if data:
            decoded = decode_base64url(data)

            if mime_type == "text/html":
                body_parts.append(html_to_text(decoded))
            elif mime_type == "text/plain":
                body_parts.append(decoded)

        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)

    return "\n".join(body_parts)


def get_header(headers, name):
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def detect_merchant(sender, subject, body):
    combined = f"{sender} {subject} {body[:1000]}".lower()

    if "amazon" in combined:
        return "Amazon"
    if "paypal" in combined:
        return "PayPal"
    if "ebay" in combined:
        return "eBay"
    if "aliexpress" in combined or "ali express" in combined:
        return "AliExpress"
    if "apple" in combined:
        return "Apple"
    if "bunnings" in combined:
        return "Bunnings"
    if "jb hi-fi" in combined or "jbhifi" in combined:
        return "JB Hi-Fi"
    if "etsy" in combined:
        return "Etsy"

    return "Unknown"


def extract_order_number(text):
    patterns = [
        r"order\s*(?:number|no\.?|#)?\s*[:#]?\s*([A-Z0-9\-]{5,})",
        r"invoice\s*(?:number|no\.?|#)?\s*[:#]?\s*([A-Z0-9\-]{5,})",
        r"receipt\s*(?:number|no\.?|#)?\s*[:#]?\s*([A-Z0-9\-]{5,})",
        r"transaction\s*(?:id|number|no\.?)?\s*[:#]?\s*([A-Z0-9\-]{5,})",
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1)

    return None


def extract_total_amount(text):
    """
    Detect likely order / invoice / receipt total.

    Returns:
        float amount if found
        None if no reliable dollar value found

    Important:
        If this returns None, the email will NOT be saved as a candidate.
    """

    if not text:
        return None

    normalised = " ".join(text.split())

    priority_patterns = [
        r"(?:order total|grand total|total paid|amount paid|payment total|you paid|paid)\D{0,60}(?:AUD\s*)?\$?\s*([0-9,]+\.\d{2})",
        r"(?:total|amount|payment)\D{0,60}(?:AUD\s*)?\$?\s*([0-9,]+\.\d{2})",
        r"(?:AUD\s*)?\$\s*([0-9,]+\.\d{2})\s*(?:total|paid)",
        r"(?:charged|debited)\D{0,60}(?:AUD\s*)?\$?\s*([0-9,]+\.\d{2})",
    ]

    for pattern in priority_patterns:
        match = re.search(pattern, normalised, re.IGNORECASE)
        if match:
            try:
                value = float(match.group(1).replace(",", ""))
                if 0 < value < 50000:
                    return round(value, 2)
            except ValueError:
                pass

    # Fallback: find all dollar amounts and use the largest.
    # This is still useful for Amazon/PayPal style emails.
    amounts = re.findall(
        r"(?:AUD\s*)?\$\s*([0-9,]+\.\d{2})",
        normalised,
        re.IGNORECASE,
    )

    parsed = []

    for amount in amounts:
        try:
            value = float(amount.replace(",", ""))
            if 0 < value < 50000:
                parsed.append(value)
        except ValueError:
            continue

    if parsed:
        return round(max(parsed), 2)

    return None


def extract_items(subject, body):
    lines = []

    for line in body.splitlines():
        line = " ".join(line.split())

        if not line:
            continue

        lower = line.lower()

        if any(skip in lower for skip in [
            "unsubscribe",
            "privacy",
            "terms",
            "copyright",
            "view online",
            "manage preferences",
            "this email was sent",
            "please do not reply",
            "customer service",
            "help centre",
        ]):
            continue

        if len(line) >= 8:
            lines.append(line)

        if len(lines) >= 10:
            break

    if lines:
        return "\n".join(lines)[:1200]

    return subject[:1200]


def is_message_already_processed(gmail_message_id):
    init_db()

    with engine.begin() as conn:
        result = conn.execute(
            text("""
                SELECT 1
                FROM gmail_processed_messages
                WHERE gmail_message_id = :gmail_message_id
                LIMIT 1
            """),
            {"gmail_message_id": gmail_message_id},
        ).first()

    return result is not None


def mark_processed(
    gmail_message_id,
    subject,
    sender,
    email_date,
    detected_type,
    status,
):
    init_db()

    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO gmail_processed_messages
                (
                    gmail_message_id,
                    subject,
                    sender,
                    email_date,
                    detected_type,
                    status
                )
                VALUES
                (
                    :gmail_message_id,
                    :subject,
                    :sender,
                    :email_date,
                    :detected_type,
                    :status
                )
                ON CONFLICT (gmail_message_id) DO UPDATE SET
                    subject = EXCLUDED.subject,
                    sender = EXCLUDED.sender,
                    email_date = EXCLUDED.email_date,
                    detected_type = EXCLUDED.detected_type,
                    status = EXCLUDED.status,
                    processed_at = CURRENT_TIMESTAMP
            """),
            {
                "gmail_message_id": gmail_message_id,
                "subject": subject,
                "sender": sender,
                "email_date": email_date,
                "detected_type": detected_type,
                "status": status,
            },
        )


def save_candidate(
    gmail_message_id,
    email_date,
    sender,
    subject,
    merchant,
    order_number,
    detected_total,
    detected_items,
    raw_snippet,
):
    init_db()

    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO gmail_order_candidates
                (
                    gmail_message_id,
                    email_date,
                    sender,
                    subject,
                    merchant,
                    order_number,
                    detected_total,
                    detected_items,
                    raw_snippet
                )
                VALUES
                (
                    :gmail_message_id,
                    :email_date,
                    :sender,
                    :subject,
                    :merchant,
                    :order_number,
                    :detected_total,
                    :detected_items,
                    :raw_snippet
                )
                ON CONFLICT (gmail_message_id) DO UPDATE SET
                    email_date = EXCLUDED.email_date,
                    sender = EXCLUDED.sender,
                    subject = EXCLUDED.subject,
                    merchant = EXCLUDED.merchant,
                    order_number = EXCLUDED.order_number,
                    detected_total = EXCLUDED.detected_total,
                    detected_items = EXCLUDED.detected_items,
                    raw_snippet = EXCLUDED.raw_snippet
            """),
            {
                "gmail_message_id": gmail_message_id,
                "email_date": email_date,
                "sender": sender,
                "subject": subject,
                "merchant": merchant,
                "order_number": order_number,
                "detected_total": detected_total,
                "detected_items": detected_items,
                "raw_snippet": raw_snippet,
            },
        )

    mark_processed(
        gmail_message_id=gmail_message_id,
        subject=subject,
        sender=sender,
        email_date=email_date,
        detected_type="order_or_invoice",
        status="candidate_saved",
    )


def scan_gmail_for_orders(max_results_per_query=10, newer_than_days=90):
    """
    Scan Gmail for order / invoice / receipt candidates.

    Important behaviour:
    - Emails with no detected dollar value are skipped.
    - Skipped emails are marked as processed, so they are not repeatedly scanned.
    - Only candidates with detected_total are saved.
    """

    service = get_gmail_service()

    queries = [
        f"from:amazon newer_than:{newer_than_days}d",
        f"from:paypal newer_than:{newer_than_days}d",
        f"from:ebay newer_than:{newer_than_days}d",
        f"from:aliexpress newer_than:{newer_than_days}d",
        f"subject:invoice newer_than:{newer_than_days}d",
        f"subject:receipt newer_than:{newer_than_days}d",
        f"subject:order newer_than:{newer_than_days}d",
        f"subject:payment newer_than:{newer_than_days}d",
    ]

    seen_message_ids = set()
    saved_count = 0
    skipped_no_amount_count = 0
    skipped_processed_count = 0

    for query in queries:
        response = service.users().messages().list(
            userId="me",
            q=query,
            maxResults=max_results_per_query,
        ).execute()

        messages = response.get("messages", [])

        for message in messages:
            message_id = message["id"]

            if message_id in seen_message_ids:
                continue

            seen_message_ids.add(message_id)

            if is_message_already_processed(message_id):
                skipped_processed_count += 1
                continue

            full_message = service.users().messages().get(
                userId="me",
                id=message_id,
                format="full",
            ).execute()

            payload = full_message.get("payload", {})
            headers = payload.get("headers", [])

            subject = get_header(headers, "Subject")
            sender = get_header(headers, "From")
            date_header = get_header(headers, "Date")

            try:
                email_date = parsedate_to_datetime(date_header)
            except Exception:
                email_date = datetime.now()

            body = extract_message_body(payload)
            combined_text = f"{subject}\n{body}"

            merchant = detect_merchant(sender, subject, body)
            order_number = extract_order_number(combined_text)
            detected_total = extract_total_amount(combined_text)
            detected_items = extract_items(subject, body)
            raw_snippet = full_message.get("snippet", "")

            # Important:
            # Do not save emails with no detected dollar amount.
            # These are usually shipping updates, promotions, account alerts, etc.
            if detected_total is None:
                mark_processed(
                    gmail_message_id=message_id,
                    subject=subject,
                    sender=sender,
                    email_date=email_date,
                    detected_type="not_order_or_invoice",
                    status="skipped_no_amount",
                )
                skipped_no_amount_count += 1
                continue

            save_candidate(
                gmail_message_id=message_id,
                email_date=email_date,
                sender=sender,
                subject=subject,
                merchant=merchant,
                order_number=order_number,
                detected_total=detected_total,
                detected_items=detected_items,
                raw_snippet=raw_snippet,
            )

            saved_count += 1

    return saved_count, len(seen_message_ids)


def load_gmail_candidates():
    init_db()

    query = """
        SELECT
            id,
            email_date,
            sender,
            subject,
            merchant,
            order_number,
            detected_total,
            detected_items,
            raw_snippet,
            imported_order_id,
            created_at
        FROM gmail_order_candidates
        ORDER BY email_date DESC NULLS LAST, id DESC
    """

    return pd.read_sql(text(query), engine)


def import_candidate_to_order(candidate_id):
    init_db()

    with engine.begin() as conn:
        candidate = conn.execute(
            text("""
                SELECT *
                FROM gmail_order_candidates
                WHERE id = :id
            """),
            {"id": int(candidate_id)},
        ).mappings().first()

        if candidate is None:
            raise ValueError("Candidate not found.")

        if candidate["detected_total"] is None:
            raise ValueError("Candidate has no detected total amount.")

        item_name = (
            candidate["detected_items"]
            or candidate["subject"]
            or "Online order"
        )

        email_date = pd.to_datetime(candidate["email_date"]).date()

        order_id = conn.execute(
            text("""
                INSERT INTO shopping_orders
                (
                    order_date,
                    merchant,
                    order_number,
                    item_name,
                    total_amount,
                    payment_method,
                    source,
                    source_email_id,
                    notes
                )
                VALUES
                (
                    :order_date,
                    :merchant,
                    :order_number,
                    :item_name,
                    :total_amount,
                    :payment_method,
                    :source,
                    :source_email_id,
                    :notes
                )
                RETURNING id
            """),
            {
                "order_date": email_date,
                "merchant": candidate["merchant"] or "Unknown",
                "order_number": candidate["order_number"],
                "item_name": item_name,
                "total_amount": float(candidate["detected_total"]),
                "payment_method": "Unknown",
                "source": "gmail",
                "source_email_id": candidate["gmail_message_id"],
                "notes": f"Imported from Gmail subject: {candidate['subject']}",
            },
        ).scalar_one()

        conn.execute(
            text("""
                UPDATE gmail_order_candidates
                SET imported_order_id = :order_id
                WHERE id = :candidate_id
            """),
            {
                "order_id": order_id,
                "candidate_id": int(candidate_id),
            },
        )

    return order_id


def purge_no_value_candidates():
    """
    Delete existing Gmail candidates with no dollar value.
    This does not delete imported shopping orders.
    """

    init_db()

    with engine.begin() as conn:
        result = conn.execute(
            text("""
                DELETE FROM gmail_order_candidates
                WHERE detected_total IS NULL
                  AND imported_order_id IS NULL
            """)
        )

    return result.rowcount
def create_shopping_order_from_candidate_data(
    gmail_message_id,
    email_date,
    merchant,
    order_number,
    detected_total,
    detected_items,
    subject,
):
    """
    Create one shopping_orders record from a Gmail candidate.

    It uses source_email_id to avoid duplicates.
    """

    init_db()

    if detected_total is None:
        return None

    order_date = pd.to_datetime(email_date).date()
    item_name = detected_items or subject or "Online order"

    with engine.begin() as conn:
        existing_order_id = conn.execute(
            text("""
                SELECT id
                FROM shopping_orders
                WHERE source_email_id = :gmail_message_id
                LIMIT 1
            """),
            {"gmail_message_id": gmail_message_id},
        ).scalar()

        if existing_order_id:
            return existing_order_id

        order_id = conn.execute(
            text("""
                INSERT INTO shopping_orders
                (
                    order_date,
                    merchant,
                    order_number,
                    item_name,
                    total_amount,
                    payment_method,
                    source,
                    source_email_id,
                    notes
                )
                VALUES
                (
                    :order_date,
                    :merchant,
                    :order_number,
                    :item_name,
                    :total_amount,
                    :payment_method,
                    :source,
                    :source_email_id,
                    :notes
                )
                RETURNING id
            """),
            {
                "order_date": order_date,
                "merchant": merchant or "Unknown",
                "order_number": order_number,
                "item_name": item_name,
                "total_amount": float(detected_total),
                "payment_method": "Unknown",
                "source": "gmail_backfill",
                "source_email_id": gmail_message_id,
                "notes": f"Backfilled from Gmail subject: {subject}",
            },
        ).scalar_one()

    return order_id


def scan_gmail_orders_by_date_range(
    start_date="2024/01/01",
    end_date=None,
    max_messages_per_query=300,
    auto_import=True,
    include_processed=False,
):
    """
    Backfill Gmail orders / receipts / invoices from a date range.

    Example:
        scan_gmail_orders_by_date_range(
            start_date="2024/01/01",
            auto_import=True
        )

    Behaviour:
    - scans Gmail with multiple search queries
    - skips emails with no dollar value
    - saves valid emails into gmail_order_candidates
    - if auto_import=True, also creates shopping_orders records
    - prevents duplicate shopping orders using source_email_id
    """

    service = get_gmail_service()

    if end_date:
        date_filter = f"after:{start_date} before:{end_date}"
    else:
        date_filter = f"after:{start_date}"

    queries = [
        f"from:amazon {date_filter}",
        f"from:paypal {date_filter}",
        f"from:ebay {date_filter}",
        f"from:aliexpress {date_filter}",
        f"subject:receipt {date_filter}",
        f"subject:invoice {date_filter}",
        f"subject:order {date_filter}",
        f"subject:\"tax invoice\" {date_filter}",
        f"subject:\"payment confirmation\" {date_filter}",
    ]

    seen_message_ids = set()

    checked_count = 0
    saved_candidate_count = 0
    imported_order_count = 0
    skipped_no_amount_count = 0
    skipped_processed_count = 0

    for query in queries:
        page_token = None
        scanned_this_query = 0

        while True:
            remaining = max_messages_per_query - scanned_this_query

            if remaining <= 0:
                break

            response = service.users().messages().list(
                userId="me",
                q=query,
                maxResults=min(100, remaining),
                pageToken=page_token,
            ).execute()

            messages = response.get("messages", [])

            if not messages:
                break

            for message in messages:
                message_id = message["id"]

                if message_id in seen_message_ids:
                    continue

                seen_message_ids.add(message_id)
                checked_count += 1
                scanned_this_query += 1

                if not include_processed and is_message_already_processed(message_id):
                    skipped_processed_count += 1
                    continue

                full_message = service.users().messages().get(
                    userId="me",
                    id=message_id,
                    format="full",
                ).execute()

                payload = full_message.get("payload", {})
                headers = payload.get("headers", [])

                subject = get_header(headers, "Subject")
                sender = get_header(headers, "From")
                date_header = get_header(headers, "Date")

                try:
                    email_date = parsedate_to_datetime(date_header)
                except Exception:
                    email_date = datetime.now()

                body = extract_message_body(payload)
                combined_text = f"{subject}\n{body}"

                merchant = detect_merchant(sender, subject, body)
                order_number = extract_order_number(combined_text)
                detected_total = extract_total_amount(combined_text)
                detected_items = extract_items(subject, body)
                raw_snippet = full_message.get("snippet", "")

                if detected_total is None:
                    mark_processed(
                        gmail_message_id=message_id,
                        subject=subject,
                        sender=sender,
                        email_date=email_date,
                        detected_type="not_order_or_invoice",
                        status="skipped_no_amount",
                    )
                    skipped_no_amount_count += 1
                    continue

                save_candidate(
                    gmail_message_id=message_id,
                    email_date=email_date,
                    sender=sender,
                    subject=subject,
                    merchant=merchant,
                    order_number=order_number,
                    detected_total=detected_total,
                    detected_items=detected_items,
                    raw_snippet=raw_snippet,
                )

                saved_candidate_count += 1

                if auto_import:
                    order_id = create_shopping_order_from_candidate_data(
                        gmail_message_id=message_id,
                        email_date=email_date,
                        merchant=merchant,
                        order_number=order_number,
                        detected_total=detected_total,
                        detected_items=detected_items,
                        subject=subject,
                    )

                    if order_id:
                        imported_order_count += 1

            page_token = response.get("nextPageToken")

            if not page_token:
                break

    return {
        "checked_unique_emails": checked_count,
        "saved_candidates": saved_candidate_count,
        "imported_orders": imported_order_count,
        "skipped_no_amount": skipped_no_amount_count,
        "skipped_already_processed": skipped_processed_count,
    }
