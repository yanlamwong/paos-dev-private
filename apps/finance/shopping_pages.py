import io

import pandas as pd
import streamlit as st

from apps.finance.shopping_services import (
    add_order,
auto_match_unmatched_orders,
    find_matching_transactions,
    import_orders_from_dataframe,
    link_order_to_transaction,
    load_orders,
    load_unmatched_orders,
    unlink_order,
)

from apps.finance.gmail_scanner import (
    import_candidate_to_order,
    load_gmail_candidates,
    scan_gmail_for_orders,
)


def show_shopping_page():
    st.title("Shopping Orders")
    st.caption("Record online orders and later match them to credit card transactions.")

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "Add Order",
            "Orders",
            "Match Transactions",
            "Import CSV",
		"Gmail Scanner",
        ]
    )

    with tab1:
        show_add_order_page()

    with tab2:
        show_orders_page()

    with tab3:
        show_match_page()

    with tab4:
        show_import_csv_page()
    with tab5:
        show_gmail_scanner_page()

def show_add_order_page():
    st.subheader("Add Online Order")

    col1, col2 = st.columns(2)

    with col1:
        order_date = st.date_input("Order date")

        merchant = st.selectbox(
            "Merchant",
            [
                "Amazon",
                "PayPal",
                "eBay",
                "AliExpress",
                "Bunnings",
                "Apple",
                "Other",
            ],
        )

        if merchant == "Other":
            merchant = st.text_input("Enter merchant name")

        order_number = st.text_input("Order number / reference")

    with col2:
        item_name = st.text_area("Item / description")

        total_amount = st.number_input(
            "Total amount",
            min_value=0.0,
            step=0.01,
            format="%.2f",
        )

        payment_method = st.selectbox(
            "Payment method",
            [
                "Credit Card",
                "PayPal",
                "Amazon",
                "Apple Pay",
                "Other",
            ],
        )

    notes = st.text_area("Notes")

    if st.button("Save order"):
        if not item_name.strip():
            st.error("Please enter item name / description.")
            return

        if total_amount <= 0:
            st.error("Please enter a valid amount.")
            return

        add_order(
            order_date=order_date,
            merchant=merchant,
            item_name=item_name,
            total_amount=total_amount,
            order_number=order_number,
            payment_method=payment_method,
            source="manual",
            notes=notes,
        )

        st.success("Order saved.")


def show_orders_page():
    st.subheader("All Shopping Orders")

    df = load_orders()

    if df.empty:
        st.info("No shopping orders recorded yet.")
        return

    st.dataframe(df, use_container_width=True)

    st.markdown("### Unlink order from transaction")

    order_id = st.number_input(
        "Order ID to unlink",
        min_value=1,
        step=1,
        key="unlink_order_id",
    )

    if st.button("Unlink selected order"):
        unlink_order(order_id)
        st.success("Order unlinked from transaction.")


def show_match_page():
    st.subheader("Match Shopping Order to Credit Card Transaction")
    st.markdown("### Auto match imported orders")

    col_auto1, col_auto2 = st.columns(2)

    with col_auto1:
        auto_days_window = st.number_input(
            "Auto-match date window +/- days",
            min_value=1,
            max_value=60,
            value=7,
            step=1,
            key="auto_match_days_window",
        )

    with col_auto2:
        auto_amount_tolerance = st.number_input(
            "Auto-match amount tolerance",
            min_value=0.0,
            max_value=100.0,
            value=1.0,
            step=0.5,
            key="auto_match_amount_tolerance",
        )

    if st.button("Auto match all imported unmatched orders"):
        result = auto_match_unmatched_orders(
            days_window=int(auto_days_window),
            amount_tolerance=float(auto_amount_tolerance),
            imported_only=True,
        )

        st.success(
            f"Checked {result['checked_orders']} orders. "
            f"Matched {result['matched_count']}. "
            f"No match {result['no_match_count']}. "
            f"Ambiguous {result['ambiguous_count']}. "
            f"Errors {result['error_count']}."
        )

        if result["matched"]:
            st.markdown("#### Matched")
            st.dataframe(result["matched"], use_container_width=True)

        if result["ambiguous"]:
            st.markdown("#### Ambiguous - manual review needed")
            st.dataframe(result["ambiguous"], use_container_width=True)

        if result["errors"]:
            st.markdown("#### Errors")
            st.dataframe(result["errors"], use_container_width=True)
    orders = load_unmatched_orders()

    if orders.empty:
        st.info("No unmatched shopping orders.")
        return

    st.markdown("### Unmatched orders")
    st.dataframe(orders, use_container_width=True)

    selected_order_id = st.number_input(
        "Order ID to match",
        min_value=1,
        step=1,
    )

    col1, col2 = st.columns(2)

    with col1:
        days_window = st.number_input(
            "Date window +/- days",
            min_value=1,
            max_value=60,
            value=7,
            step=1,
        )

    with col2:
        amount_tolerance = st.number_input(
            "Amount tolerance",
            min_value=0.0,
            max_value=100.0,
            value=1.0,
            step=0.5,
        )

    if st.button("Find possible matches"):
        matches = find_matching_transactions(
            selected_order_id,
            days_window=days_window,
            amount_tolerance=amount_tolerance,
        )

        st.session_state["shopping_match_order_id"] = selected_order_id
        st.session_state["shopping_matches"] = matches

    if "shopping_matches" in st.session_state:
        matches = st.session_state["shopping_matches"]

        if matches.empty:
            st.warning("No matching credit card transactions found.")
        else:
            st.markdown("### Possible credit card matches")
            st.dataframe(matches, use_container_width=True)

            transaction_id = st.number_input(
                "Transaction ID to link",
                min_value=1,
                step=1,
                key="link_transaction_id",
            )

            if st.button("Link order to this transaction"):
                link_order_to_transaction(
                    st.session_state["shopping_match_order_id"],
                    transaction_id,
                )

                st.success("Order linked to credit card transaction.")


def show_import_csv_page():
    st.subheader("Import Online Orders from CSV")

    st.write(
        "Use this if you manually prepare a CSV from Amazon, PayPal, eBay, "
        "or copied order records."
    )

    uploaded_file = st.file_uploader(
        "Upload orders CSV",
        type=["csv"],
    )

    if uploaded_file is None:
        st.info("CSV should contain columns such as date, merchant, item, amount, order number.")
        return

    try:
        df = pd.read_csv(io.BytesIO(uploaded_file.getvalue()))
    except Exception as e:
        st.error(f"Could not read CSV: {e}")
        return

    st.markdown("### Preview")
    st.dataframe(df.head(20), use_container_width=True)

    columns = list(df.columns)

    st.markdown("### Map columns")

    order_date_col = st.selectbox("Order date column", columns)
    merchant_col = st.selectbox("Merchant column", columns)
    item_col = st.selectbox("Item / description column", columns)
    amount_col = st.selectbox("Total amount column", columns)

    optional_columns = [""] + columns

    order_number_col = st.selectbox("Order number column", optional_columns)
    payment_method_col = st.selectbox("Payment method column", optional_columns)
    notes_col = st.selectbox("Notes column", optional_columns)

    if st.button("Import orders"):
        column_map = {
            "order_date": order_date_col,
            "merchant": merchant_col,
            "item_name": item_col,
            "total_amount": amount_col,
        }

        if order_number_col:
            column_map["order_number"] = order_number_col

        if payment_method_col:
            column_map["payment_method"] = payment_method_col

        if notes_col:
            column_map["notes"] = notes_col

        imported, skipped = import_orders_from_dataframe(df, column_map)

        st.success(f"Imported {imported} orders. Skipped {skipped}.")

def show_gmail_scanner_page():
    st.subheader("Gmail Order / Invoice Scanner")

    st.write(
        "This scans Gmail for likely order, invoice, and receipt emails. "
        "It saves them as candidates first, so you can review before importing."
    )

    col1, col2 = st.columns(2)

    with col1:
        newer_than_days = st.number_input(
            "Scan emails newer than days",
            min_value=1,
            max_value=365,
            value=90,
            step=1,
        )

    with col2:
        max_results = st.number_input(
            "Max emails per search",
            min_value=1,
            max_value=50,
            value=10,
            step=1,
        )

    if st.button("Scan Gmail now"):
        try:
            saved_count, seen_count = scan_gmail_for_orders(
                max_results_per_query=int(max_results),
                newer_than_days=int(newer_than_days),
            )

            st.success(
                f"Scan complete. Checked {seen_count} unique emails. "
                f"Saved/updated {saved_count} candidates."
            )

        except Exception as e:
            st.error(f"Gmail scan failed: {e}")

    st.markdown("### Detected Gmail candidates")

    candidates = load_gmail_candidates()

    if candidates.empty:
        st.info("No Gmail order candidates found yet.")
        return

    st.dataframe(candidates, use_container_width=True)

    st.markdown("### Import candidate as shopping order")

    candidate_id = st.number_input(
        "Candidate ID",
        min_value=1,
        step=1,
    )

    if st.button("Import selected candidate"):
        try:
            order_id = import_candidate_to_order(candidate_id)
            st.success(f"Imported as shopping order ID {order_id}.")
        except Exception as e:
            st.error(f"Could not import candidate: {e}")
