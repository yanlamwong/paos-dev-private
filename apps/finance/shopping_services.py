
import pandas as pd
from sqlalchemy import text

from core.database import engine, init_db


def add_order(
    order_date,
    merchant,
    item_name,
    total_amount,
    order_number=None,
    payment_method=None,
    source="manual",
    source_file=None,
    notes=None,
):
    init_db()

    with engine.begin() as conn:
        conn.execute(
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
                    source_file,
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
                    :source_file,
                    :notes
                )
            """),
            {
                "order_date": order_date,
                "merchant": merchant,
                "order_number": order_number,
                "item_name": item_name,
                "total_amount": round(float(total_amount), 2),
                "payment_method": payment_method,
                "source": source,
                "source_file": source_file,
                "notes": notes,
            },
        )


def load_orders():
    init_db()

    query = """
        SELECT
            id,
            order_date,
            merchant,
            order_number,
            item_name,
            total_amount,
            payment_method,
            source,
            linked_transaction_id,
            notes,
            created_at
        FROM shopping_orders
        ORDER BY order_date DESC, id DESC
    """

    return pd.read_sql(text(query), engine)


def load_unmatched_orders():
    init_db()

    query = """
        SELECT
            id,
            order_date,
            merchant,
            order_number,
            item_name,
            total_amount,
            payment_method,
            notes
        FROM shopping_orders
        WHERE linked_transaction_id IS NULL
        ORDER BY order_date DESC, id DESC
    """

    return pd.read_sql(text(query), engine)

def find_matching_transactions(order_id, days_window=7, amount_tolerance=1.00):
    init_db()

    order_query = """
        SELECT
            id,
            order_date,
            merchant,
            item_name,
            total_amount,
            payment_method
        FROM shopping_orders
        WHERE id = :order_id
    """

    with engine.begin() as conn:
        order = conn.execute(
            text(order_query),
            {"order_id": int(order_id)},
        ).mappings().first()

    if order is None:
        return pd.DataFrame()

    merchant = (order["merchant"] or "").lower()
    payment_method = (order["payment_method"] or "").lower()

    keywords = []

    if "amazon" in merchant:
        keywords.append("amazon")

    if "paypal" in payment_method or "paypal" in merchant:
        keywords.append("paypal")

    if "ebay" in merchant:
        keywords.append("ebay")

    if "aliexpress" in merchant or "ali express" in merchant:
        keywords.append("ali")

    keyword_filter = ""
    params = {
        "order_date": order["order_date"],
        "total_amount": float(order["total_amount"]),
        "days_window": int(days_window),
        "amount_tolerance": float(amount_tolerance),
    }

    if keywords:
        keyword_clauses = []

        for idx, keyword in enumerate(keywords):
            key = f"keyword_{idx}"
            keyword_clauses.append(f"LOWER(description) LIKE :{key}")
            params[key] = f"%{keyword}%"

        keyword_filter = "AND (" + " OR ".join(keyword_clauses) + ")"

    query = f"""
        SELECT
            id,
            transaction_date,
            description,
            amount,
            category,
            source_file
        FROM finance_transactions
        WHERE amount > 0
          AND ABS(amount - :total_amount) <= :amount_tolerance
          AND transaction_date BETWEEN
                CAST(:order_date AS date) - (:days_window * INTERVAL '1 day')
                AND
                CAST(:order_date AS date) + (:days_window * INTERVAL '1 day')
          {keyword_filter}
        ORDER BY
            ABS(amount - :total_amount),
            ABS(transaction_date - CAST(:order_date AS date))
    """

    return pd.read_sql(text(query), engine, params=params)





def link_order_to_transaction(order_id, transaction_id):
    init_db()

    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE shopping_orders
                SET linked_transaction_id = :transaction_id
                WHERE id = :order_id
            """),
            {
                "order_id": int(order_id),
                "transaction_id": int(transaction_id),
            },
        )


def unlink_order(order_id):
    init_db()

    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE shopping_orders
                SET linked_transaction_id = NULL
                WHERE id = :order_id
            """),
            {"order_id": int(order_id)},
        )


def import_orders_from_dataframe(df, column_map):
    """
    Import shopping orders from CSV.

    column_map example:
    {
        "order_date": "Date",
        "merchant": "Merchant",
        "item_name": "Item",
        "total_amount": "Amount",
        "order_number": "Order Number",
        "payment_method": "Payment Method",
        "notes": "Notes"
    }
    """
    imported = 0
    skipped = 0

    for _, row in df.iterrows():
        try:
            order_date = pd.to_datetime(row[column_map["order_date"]]).date()
            merchant = str(row[column_map["merchant"]]).strip()
            item_name = str(row[column_map["item_name"]]).strip()
            total_amount = float(str(row[column_map["total_amount"]]).replace("$", "").replace(",", ""))

            order_number = None
            payment_method = None
            notes = None

            if column_map.get("order_number"):
                order_number = str(row[column_map["order_number"]]).strip()

            if column_map.get("payment_method"):
                payment_method = str(row[column_map["payment_method"]]).strip()

            if column_map.get("notes"):
                notes = str(row[column_map["notes"]]).strip()

            add_order(
                order_date=order_date,
                merchant=merchant,
                item_name=item_name,
                total_amount=total_amount,
                order_number=order_number,
                payment_method=payment_method,
                source="csv",
                notes=notes,
            )

            imported += 1

        except Exception:
            skipped += 1

    return imported, skipped

def auto_match_unmatched_orders(
    days_window=7,
    amount_tolerance=1.00,
    imported_only=True,
):
    """
    Automatically match unmatched shopping orders to finance transactions.

    Safety rule:
    - Only auto-link if exactly one possible transaction match is found.
    - If zero matches, leave unmatched.
    - If more than one match, leave for manual review.
    """

    init_db()

    source_filter = ""
    params = {}

    if imported_only:
        source_filter = """
            AND source IN ('gmail', 'gmail_backfill', 'csv')
        """

    orders_query = f"""
        SELECT
            id,
            order_date,
            merchant,
            order_number,
            item_name,
            total_amount,
            payment_method,
            source
        FROM shopping_orders
        WHERE linked_transaction_id IS NULL
        {source_filter}
        ORDER BY order_date DESC, id DESC
    """

    orders = pd.read_sql(text(orders_query), engine, params=params)

    matched = []
    no_match = []
    ambiguous = []
    errors = []

    for _, order in orders.iterrows():
        order_id = int(order["id"])

        try:
            matches = find_matching_transactions(
                order_id=order_id,
                days_window=days_window,
                amount_tolerance=amount_tolerance,
            )

            if matches.empty:
                no_match.append(order_id)
                continue

            if len(matches) == 1:
                transaction_id = int(matches.iloc[0]["id"])

                link_order_to_transaction(
                    order_id=order_id,
                    transaction_id=transaction_id,
                )

                matched.append({
                    "order_id": order_id,
                    "transaction_id": transaction_id,
                    "merchant": order["merchant"],
                    "amount": float(order["total_amount"]),
                })

            else:
                ambiguous.append({
                    "order_id": order_id,
                    "merchant": order["merchant"],
                    "amount": float(order["total_amount"]),
                    "possible_matches": len(matches),
                })

        except Exception as e:
            errors.append({
                "order_id": order_id,
                "error": str(e),
            })

    return {
        "checked_orders": len(orders),
        "matched_count": len(matched),
        "no_match_count": len(no_match),
        "ambiguous_count": len(ambiguous),
        "error_count": len(errors),
        "matched": matched,
        "no_match": no_match,
        "ambiguous": ambiguous,
        "errors": errors,
    }
