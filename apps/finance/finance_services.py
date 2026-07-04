import hashlib

import pandas as pd
from sqlalchemy import text

from core.database import engine, init_db
from apps.finance.categoriser import categorise_transaction


def make_unique_hash(transaction_date, description, amount):
    raw = f"{transaction_date}|{description}|{amount}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def import_transactions(normalised_df, source_file):
    """
    Import extracted transactions into PostgreSQL.

    Expected columns:
    - transaction_date
    - description
    - amount
    """
    init_db()

    if normalised_df is None or normalised_df.empty:
        return 0, 0

    clean_df = normalised_df.dropna(subset=["transaction_date"])

    imported_count = 0
    skipped_count = 0

    with engine.begin() as conn:
        for _, row in clean_df.iterrows():
            transaction_date = row["transaction_date"]
            description = str(row["description"]).strip()

            try:
                amount = round(float(row["amount"]), 2)
            except Exception:
                skipped_count += 1
                continue

            category = categorise_transaction(description)
            unique_hash = make_unique_hash(transaction_date, description, amount)

            result = conn.execute(
                text("""
                    INSERT INTO finance_transactions
                    (
                        transaction_date,
                        description,
                        amount,
                        category,
                        source_file,
                        unique_hash
                    )
                    VALUES
                    (
                        :transaction_date,
                        :description,
                        :amount,
                        :category,
                        :source_file,
                        :unique_hash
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
                },
            )

            if result.rowcount == 1:
                imported_count += 1
            else:
                skipped_count += 1

    return imported_count, skipped_count

##
def load_transactions():
    init_db()

    query = """
        SELECT
            ft.id,
            ft.transaction_date,
            ft.description,
            ft.amount,
            ft.category,
            ft.account_name,
            ft.account_type,
            ft.flow_type,
            ft.source_file,
            ft.imported_at,

            STRING_AGG(
                'Order ID ' || so.id::text ||
                ' | ' || COALESCE(so.merchant, 'Unknown') ||
                ' | $' || TO_CHAR(so.total_amount, 'FM999999990.00'),
                E'\n'
                ORDER BY so.order_date, so.id
            ) AS matched_order_summary,

            STRING_AGG(
                COALESCE(so.item_name, ''),
                E'\n---\n'
                ORDER BY so.order_date, so.id
            ) AS matched_order_description,

            STRING_AGG(
                COALESCE(so.order_number, ''),
                E'\n'
                ORDER BY so.order_date, so.id
            ) AS matched_order_number

        FROM finance_transactions ft
        LEFT JOIN shopping_orders so
            ON so.linked_transaction_id = ft.id

        GROUP BY
            ft.id,
            ft.transaction_date,
            ft.description,
            ft.amount,
            ft.category,
            ft.account_name,
            ft.account_type,
            ft.flow_type,
            ft.source_file,
            ft.imported_at

        ORDER BY
            ft.transaction_date DESC,
            ft.id DESC
    """

    return pd.read_sql(text(query), engine)
##
def get_spending_by_category(start_date=None, end_date=None):
    init_db()

    where_clause = """
        WHERE amount > 0
          AND COALESCE(flow_type, 'expense') IN ('expense', 'unknown')
    """

    params = {}

    if start_date:
        where_clause += " AND transaction_date >= :start_date"
        params["start_date"] = start_date

    if end_date:
        where_clause += " AND transaction_date <= :end_date"
        params["end_date"] = end_date

    query = f"""
        SELECT
            category,
            SUM(amount) AS total_amount
        FROM finance_transactions
        {where_clause}
        GROUP BY category
        ORDER BY total_amount DESC
    """

    return pd.read_sql(text(query), engine, params=params)
##
def update_transaction_category(transaction_id, new_category):
    init_db()

    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE finance_transactions
                SET category = :category
                WHERE id = :id
            """),
            {
                "category": new_category,
                "id": int(transaction_id),
            },
        )
