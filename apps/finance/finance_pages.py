import math

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from apps.finance.bank_pdf_importer import (
    extract_bank_transactions_from_pdf,
    import_bank_transactions,
)
from apps.finance.pdf_importer import extract_transactions_from_pdf
from apps.finance.finance_services import (
    get_spending_by_category,
    import_transactions,
    load_transactions,
    update_transaction_category,
)

##
def show_finance_page():
    st.title("Finance")
    st.caption("Import statements, categorise spending/income, and view charts.")

    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "Dashboard",
            "Import Credit Card PDF",
            "Import Saving Account PDF",
            "Transactions",
        ]
    )

    with tab1:
        show_dashboard()

    with tab2:
        show_pdf_import_page()

    with tab3:
        show_bank_pdf_import_page()

    with tab4:
        show_transactions_page()
##
def show_dashboard():
    st.subheader("Spending Dashboard")

    df = load_transactions()

    if df.empty:
        st.info("No transactions imported yet.")
        return

    df["transaction_date"] = pd.to_datetime(df["transaction_date"])

    col1, col2 = st.columns(2)

    with col1:
        start_date = st.date_input(
            "Start date",
            value=df["transaction_date"].min().date(),
        )

    with col2:
        end_date = st.date_input(
            "End date",
            value=df["transaction_date"].max().date(),
        )

    spending = get_spending_by_category(start_date, end_date)

    if spending.empty:
        st.info("No spending found for this period.")
        return

    spending["total_amount"] = spending["total_amount"].astype(float)

    total_spending = spending["total_amount"].sum()

    if total_spending <= 0:
        st.info("No positive spending found for this period.")
        return

    st.metric("Total spending", f"${total_spending:,.2f}")

    st.markdown("### Spending by category")
    st.dataframe(spending, use_container_width=True, hide_index=True)

    spending["percentage"] = spending["total_amount"] / total_spending * 100

    major_spending = spending[spending["percentage"] >= 3].copy()
    small_spending = spending[spending["percentage"] < 3].copy()

    if not small_spending.empty:
        other_row = pd.DataFrame(
            [
                {
                    "category": "Other small items",
                    "total_amount": small_spending["total_amount"].sum(),
                    "percentage": small_spending["percentage"].sum(),
                }
            ]
        )
        chart_df = pd.concat([major_spending, other_row], ignore_index=True)
    else:
        chart_df = major_spending

    show_arrow_pie_chart(chart_df, total_spending)


def show_arrow_pie_chart(chart_df: pd.DataFrame, total_spending: float):
    st.markdown("### Spending pie chart")

    fig, ax = plt.subplots(figsize=(6.5, 4.8), dpi=120)

    wedges, _ = ax.pie(
        chart_df["total_amount"],
        startangle=90,
        radius=0.82,
        labels=None,
        wedgeprops={
            "width": 0.42,
            "edgecolor": "white",
            "linewidth": 1,
        },
    )

    ax.set_title("Spending by Category", fontsize=12, pad=10)

    for wedge, (_, row) in zip(wedges, chart_df.iterrows()):
        amount = float(row["total_amount"])
        percentage = amount / total_spending * 100
        category = row["category"]

        angle = (wedge.theta1 + wedge.theta2) / 2.0

        x = math.cos(math.radians(angle))
        y = math.sin(math.radians(angle))

        arrow_x = 0.68 * x
        arrow_y = 0.68 * y

        text_x = 1.08 * x
        text_y = 1.08 * y

        horizontal_align = "left" if x >= 0 else "right"

        label = f"{category}\n${amount:,.0f} ({percentage:.1f}%)"

        ax.annotate(
            label,
            xy=(arrow_x, arrow_y),
            xytext=(text_x, text_y),
            ha=horizontal_align,
            va="center",
            fontsize=8.5,
            arrowprops={
                "arrowstyle": "->",
                "linewidth": 0.8,
                "shrinkA": 0,
                "shrinkB": 0,
                "connectionstyle": "arc3,rad=0.15",
            },
        )

    ax.set_aspect("equal")
    ax.set_xlim(-1.45, 1.45)
    ax.set_ylim(-1.25, 1.25)

    plt.tight_layout()

    st.pyplot(fig, use_container_width=False)

    plt.close(fig)


def show_pdf_import_page():
    st.subheader("Import Credit Card PDF Statement")

    st.info(
        "Use the statement end date shown on the PDF. "
        "This helps correctly handle statements that cross New Year, "
        "for example Dec transactions in a Jan statement."
    )

    statement_end_date = st.date_input(
        "Statement end date",
        value=pd.Timestamp.today().date(),
    )

    uploaded_file = st.file_uploader(
        "Upload credit card statement PDF",
        type=["pdf"],
    )

    if uploaded_file is None:
        st.info("Upload a PDF credit card statement to begin.")
        return

    if st.button("Extract PDF"):
        try:
            saved_path, lines, transactions = extract_transactions_from_pdf(
                uploaded_file,
                statement_end_date,
            )

            st.session_state["pdf_saved_path"] = saved_path
            st.session_state["pdf_lines"] = lines
            st.session_state["pdf_transactions"] = transactions

            st.success(f"PDF saved to NAS: {saved_path}")

        except Exception as e:
            st.error(f"PDF extraction failed: {e}")
            return

    if "pdf_lines" in st.session_state:
        with st.expander("Show extracted PDF text"):
            st.text("\n".join(st.session_state["pdf_lines"][:300]))

    if "pdf_transactions" in st.session_state:
        transactions = st.session_state["pdf_transactions"]
        saved_path = st.session_state["pdf_saved_path"]

        st.markdown("### Extracted transaction preview")

        if transactions.empty:
            st.warning(
                "No transactions detected. "
                "This PDF format may need a custom parser."
            )
            return

        st.dataframe(transactions, use_container_width=True, hide_index=True)

        st.write(f"Detected transactions: {len(transactions)}")

        future_transactions = transactions[
            pd.to_datetime(transactions["transaction_date"]).dt.date
            > pd.Timestamp.today().date()
        ]

        if not future_transactions.empty:
            st.warning(
                "Some extracted transactions are dated in the future. "
                "Please check the statement end date before importing."
            )
            st.dataframe(
                future_transactions,
                use_container_width=True,
                hide_index=True,
            )

        if st.button("Import extracted transactions"):
            imported, skipped = import_transactions(
                transactions,
                source_file=saved_path,
            )

            st.success(
                f"Imported {imported} transactions. "
                f"Skipped {skipped} duplicates/errors."
            )
# 1
def show_transactions_page():
    st.subheader("Transactions")

    df = load_transactions()

    if df.empty:
        st.info("No transactions imported yet.")
        return

    for col in [
        "matched_order_summary",
        "matched_order_description",
        "matched_order_number",
        "account_name",
        "account_type",
        "flow_type",
        "balance_after",
    ]:
        if col not in df.columns:
            df[col] = None

    df["transaction_date"] = pd.to_datetime(df["transaction_date"])
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0)

    st.markdown("### Filters")

    filter_col1, filter_col2, filter_col3 = st.columns(3)

    with filter_col1:
        date_range = st.date_input(
            "Transaction date range",
            value=(
                df["transaction_date"].min().date(),
                df["transaction_date"].max().date(),
            ),
        )

    with filter_col2:
        account_options = sorted(
            [
                x for x in df["account_name"].dropna().unique().tolist()
                if str(x).strip()
            ]
        )

        selected_accounts = st.multiselect(
            "Account",
            account_options,
            default=account_options,
        )

    with filter_col3:
        flow_options = sorted(
            [
                x for x in df["flow_type"].dropna().unique().tolist()
                if str(x).strip()
            ]
        )

        selected_flows = st.multiselect(
            "Flow type",
            flow_options,
            default=flow_options,
        )

    filter_col4, filter_col5, filter_col6 = st.columns(3)

    with filter_col4:
        category_options = sorted(
            [
                x for x in df["category"].dropna().unique().tolist()
                if str(x).strip()
            ]
        )

        selected_categories = st.multiselect(
            "Category",
            category_options,
            default=category_options,
        )

    with filter_col5:
        matched_filter = st.selectbox(
            "Matched order filter",
            [
                "All transactions",
                "Only matched orders",
                "Only unmatched transactions",
            ],
        )

    with filter_col6:
        search_text = st.text_input(
            "Search description / order text",
            placeholder="e.g. Amazon, PayPal, Woolworths",
        )

    amount_col1, amount_col2 = st.columns(2)

    with amount_col1:
        min_amount = st.number_input(
            "Minimum amount",
            value=float(df["amount"].min()),
            step=1.0,
        )

    with amount_col2:
        max_amount = st.number_input(
            "Maximum amount",
            value=float(df["amount"].max()),
            step=1.0,
        )

    display_df = df.copy()

    # Date filter
    if isinstance(date_range, tuple) and len(date_range) == 2:
        start_date, end_date = date_range

        display_df = display_df[
            (display_df["transaction_date"].dt.date >= start_date)
            & (display_df["transaction_date"].dt.date <= end_date)
        ]

    # Account filter
    if selected_accounts:
        display_df = display_df[
            display_df["account_name"].isin(selected_accounts)
        ]

    # Flow type filter
    if selected_flows:
        display_df = display_df[
            display_df["flow_type"].isin(selected_flows)
        ]

    # Category filter
    if selected_categories:
        display_df = display_df[
            display_df["category"].isin(selected_categories)
        ]

    # Amount filter
    display_df = display_df[
        (display_df["amount"] >= min_amount)
        & (display_df["amount"] <= max_amount)
    ]

    # Matched / unmatched filter
    if matched_filter == "Only matched orders":
        display_df = display_df[
            display_df["matched_order_description"].notna()
        ]

    elif matched_filter == "Only unmatched transactions":
        display_df = display_df[
            display_df["matched_order_description"].isna()
        ]

    # Text search filter
    if search_text.strip():
        search = search_text.strip().lower()

        display_df = display_df[
            display_df["description"].fillna("").str.lower().str.contains(search)
            |
            display_df["matched_order_description"].fillna("").str.lower().str.contains(search)
            |
            display_df["matched_order_summary"].fillna("").str.lower().str.contains(search)
            |
            display_df["source_file"].fillna("").str.lower().str.contains(search)
        ]

    st.markdown("### Transaction results")

    result_col1, result_col2, result_col3 = st.columns(3)

    with result_col1:
        st.metric("Rows shown", len(display_df))

    with result_col2:
        income_total = display_df[
            display_df["flow_type"] == "income"
        ]["amount"].abs().sum()
        st.metric("Income shown", f"${income_total:,.2f}")

    with result_col3:
        expense_total = display_df[
            display_df["flow_type"] == "expense"
        ]["amount"].abs().sum()
        st.metric("Expense shown", f"${expense_total:,.2f}")

    default_columns = [
        "id",
        "transaction_date",
        "account_name",
        "account_type",
        "description",
        "amount",
        "flow_type",
        "category",
        "balance_after",
        "matched_order_summary",
        "matched_order_description",
        "source_file",
    ]

    available_columns = [
        col for col in default_columns if col in display_df.columns
    ]

    selected_columns = st.multiselect(
        "Columns to display",
        available_columns,
        default=available_columns,
    )

    if selected_columns:
        st.dataframe(
            display_df[selected_columns],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.warning("Please select at least one column to display.")

    st.markdown("### View matched order detail")

    matched_df = df[df["matched_order_description"].notna()].copy()

    if matched_df.empty:
        st.info("No matched online orders yet.")
    else:
        selected_transaction_id = st.selectbox(
            "Select matched transaction",
            matched_df["id"].tolist(),
            format_func=lambda transaction_id: format_transaction_option(
                matched_df,
                transaction_id,
            ),
        )

        selected_row = matched_df[
            matched_df["id"] == selected_transaction_id
        ].iloc[0]

        st.write("Credit card description:")
        st.write(selected_row["description"])

        st.write("Matched order summary:")
        st.write(selected_row["matched_order_summary"])

        st.write("Matched order description:")
        st.text(selected_row["matched_order_description"])

        if selected_row["matched_order_number"]:
            st.write("Matched order number:")
            st.text(selected_row["matched_order_number"])

    st.markdown("### Change transaction category")

    transaction_id = st.number_input(
        "Transaction ID",
        min_value=1,
        step=1,
    )

    category_edit_options = [
        "Income",
        "Uncategorised",
        "Groceries",
        "Transport",
        "Coffee / Eating Out",
        "Shopping",
        "Health",
        "Utilities",
        "Subscriptions",
        "Travel",
        "Transfer",
        "Transfer / Payment",
        "Other",
    ]

    new_category = st.selectbox(
        "New category",
        category_edit_options,
    )

    if st.button("Update category"):
        update_transaction_category(transaction_id, new_category)
        st.success("Category updated. Refresh the page to see the change.")
## 1
def show_bank_pdf_import_page():
    st.subheader("Import Saving Account PDF Statement")

    st.info(
        "Use this for saving/current account PDF statements. "
        "It tries to detect income, expenses and transfers. "
        "PDF bank statements vary a lot, so check the preview before importing."
    )

    account_name = st.text_input(
        "Account name",
        value="Saving Account",
    )

    statement_end_date = st.date_input(
        "Statement end date",
        value=pd.Timestamp.today().date(),
        key="bank_statement_end_date",
    )

    amount_format_label = st.selectbox(
        "PDF amount format",
        [
            "Transaction amount + balance at end of line",
            "Transaction amount only at end of line",
        ],
    )

    amount_format = (
        "transaction_plus_balance"
        if amount_format_label == "Transaction amount + balance at end of line"
        else "transaction_only"
    )

    rows_order_label = st.selectbox(
        "PDF transaction order",
        [
            "Oldest first",
            "Newest first",
        ],
    )

    rows_order = (
        "oldest_first"
        if rows_order_label == "Oldest first"
        else "newest_first"
    )

    uploaded_file = st.file_uploader(
        "Upload saving account PDF statement",
        type=["pdf"],
        key="saving_account_pdf_uploader",
    )

    if uploaded_file is None:
        st.info("Upload a saving account PDF statement to begin.")
        return

    if st.button("Extract Saving Account PDF"):
        try:
            saved_path, lines, transactions = extract_bank_transactions_from_pdf(
                uploaded_file=uploaded_file,
                statement_end_date=statement_end_date,
                account_name=account_name,
                amount_format=amount_format,
                rows_order=rows_order,
            )

            st.session_state["bank_pdf_saved_path"] = saved_path
            st.session_state["bank_pdf_lines"] = lines
            st.session_state["bank_pdf_transactions"] = transactions

            st.success(f"PDF saved to NAS: {saved_path}")

        except Exception as e:
            st.error(f"Bank PDF extraction failed: {e}")
            return

    if "bank_pdf_lines" in st.session_state:
        with st.expander("Show extracted bank PDF text"):
            st.text("\n".join(st.session_state["bank_pdf_lines"][:300]))

    if "bank_pdf_transactions" in st.session_state:
        transactions = st.session_state["bank_pdf_transactions"]
        saved_path = st.session_state["bank_pdf_saved_path"]

        st.markdown("### Extracted saving account transaction preview")

        if transactions.empty:
            st.warning(
                "No transactions detected. "
                "This PDF format may need a custom parser."
            )
            return

        preview_columns = [
            "transaction_date",
            "description",
            "amount",
            "balance",
            "flow_type",
            "category",
            "account_name",
            "raw_line",
        ]

        existing_columns = [
            col for col in preview_columns if col in transactions.columns
        ]

        st.dataframe(
            transactions[existing_columns],
            use_container_width=True,
            hide_index=True,
        )

        st.write(f"Detected transactions: {len(transactions)}")

        unknown_df = transactions[transactions["flow_type"] == "unknown"]

        if not unknown_df.empty:
            st.warning(
                f"{len(unknown_df)} transactions have unknown flow type. "
                "They will still import, but you may need to categorise them later."
            )

        income_total = transactions.loc[
            transactions["flow_type"] == "income",
            "amount",
        ].sum()

        expense_total = transactions.loc[
            transactions["flow_type"] == "expense",
            "amount",
        ].sum()

        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric("Detected income", f"${income_total:,.2f}")

        with col2:
            st.metric("Detected expense", f"${expense_total:,.2f}")

        with col3:
            st.metric("Unknown rows", len(unknown_df))

        if st.button("Import saving account transactions"):
            imported, skipped = import_bank_transactions(
                transactions,
                source_file=saved_path,
            )

            st.success(
                f"Imported {imported} transactions. "
                f"Skipped {skipped} duplicates/errors."
            )
def format_transaction_option(df: pd.DataFrame, transaction_id: int) -> str:
    row = df[df["id"] == transaction_id].iloc[0]

    transaction_date = row["transaction_date"]
    amount = float(row["amount"])
    description = str(row["description"])[:80]

    return (
        f"Transaction ID {transaction_id} | "
        f"{transaction_date} | "
        f"${amount:,.2f} | "
        f"{description}"
    )
