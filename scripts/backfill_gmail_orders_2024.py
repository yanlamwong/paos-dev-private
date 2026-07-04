import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))

from apps.finance.gmail_scanner import scan_gmail_orders_by_date_range


if __name__ == "__main__":
    result = scan_gmail_orders_by_date_range(
        start_date="2024/01/01",
        end_date=None,
        max_messages_per_query=100,
        auto_import=True,
        include_processed=False,
    )

    print("Gmail backfill complete:")
    for key, value in result.items():
        print(f"{key}: {value}")
