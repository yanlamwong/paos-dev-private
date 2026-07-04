from sqlalchemy import create_engine, text
from core.config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


def init_db():
    with engine.begin() as conn:
        # Finance transactions
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS finance_transactions (
                id SERIAL PRIMARY KEY,
                transaction_date DATE NOT NULL,
                description TEXT NOT NULL,
                amount NUMERIC(12, 2) NOT NULL,
                category TEXT NOT NULL DEFAULT 'Uncategorised',
                source_file TEXT,
                unique_hash TEXT UNIQUE,
                imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """))

        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS finance_category_rules (
                id SERIAL PRIMARY KEY,
                keyword TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL,
                priority INTEGER DEFAULT 100
            );
        """))

        # Shopping orders
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS shopping_orders (
                id SERIAL PRIMARY KEY,
                order_date DATE NOT NULL,
                merchant TEXT NOT NULL,
                order_number TEXT,
                item_name TEXT NOT NULL,
                total_amount NUMERIC(12, 2) NOT NULL,
                payment_method TEXT,
                source TEXT,
                source_file TEXT,
                notes TEXT,
                linked_transaction_id INTEGER REFERENCES finance_transactions(id) ON DELETE SET NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """))

        conn.execute(text("""
            ALTER TABLE shopping_orders
            ADD COLUMN IF NOT EXISTS source_email_id TEXT;
        """))

        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS gmail_order_candidates (
                id SERIAL PRIMARY KEY,
                gmail_message_id TEXT UNIQUE NOT NULL,
                email_date TIMESTAMP,
                sender TEXT,
                subject TEXT,
                merchant TEXT,
                order_number TEXT,
                detected_total NUMERIC(12, 2),
                detected_items TEXT,
                raw_snippet TEXT,
                imported_order_id INTEGER REFERENCES shopping_orders(id) ON DELETE SET NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """))

        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS gmail_processed_messages (
                gmail_message_id TEXT PRIMARY KEY,
                subject TEXT,
                sender TEXT,
                email_date TIMESTAMP,
                detected_type TEXT,
                status TEXT,
                processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """))
