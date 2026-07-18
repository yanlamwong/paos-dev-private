import math

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from apps.finance.bank_pdf_importer import (
    extract_bank_transactions_from_pdf,
    import_bank_transactions,
)
from apps.finance.finance_services import (
    get_spending_by_category,
    import_transactions,
    load_transactions,
    update_transaction_category,
)
from apps.finance.pdf_importer import extract_transactions_from_pdf


def _non_empty_options(series: pd.Series) -> list[str]:
    """Return sorted, unique, non-empty strings from a pandas Series."""
    values = {
        str(value).strip()
        for value in series.dropna().tolist()
        if str(value).strip()
    }
    return sorted(values, key=str.lower)


def _matched_order_mask(df: pd.DataFrame) -> pd.Series:
    """Return True for rows that contain a matched order description."""
    descriptions = df["matched_order_description"].fillna("").astype(str).str.strip()
    return descriptions.ne("")


def apply_transaction_filter(
    df: pd.DataFrame,
    key_prefix: str = "transactions",
) -> pd.DataFrame:
    """
    Show one filter selector and only the control needed for that filter.

    This keeps the page clean while still allowing filtering by date, account,
    flow type, category, matched-order status, text, or amount.
    """
    filtered_df = df.copy()

    with st.expander("Filter transactions", expanded=True):
        filter_type = st.selectbox(
            "Filter by",
            options=[
                "No filter",
                "Date range",
                "Account",
                "Flow type",
                "Category",
                "Matched order",
                "Description / order text",
                "Amount range",
            ],
            key=f"{key_prefix}_filter_type",
        )

        if filter_type == "Date range":
            valid_dates = filtered_df["transaction_date"].dropna()

            if valid_dates.empty:
                st.warning("No valid transaction dates were found.")
            else:
                date_range = st.date_input(
                    "Select transaction date range",
                    value=(
                        valid_dates.min().date(),
                        valid_dates.max().date(),
                    ),
                    key=f"{key_prefix}_date_range",
                )

                if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
                    start_date, end_date = date_range
                    filtered_df = filtered_df[
                        filtered_df["transaction_date"]
                        .dt.date
                        .between(start_date, end_date)
                    ]
                else:
                    st.info("Select both a start date and an end date.")

        elif filter_type == "Account":
            account_options = _non_empty_options(filtered_df["account_name"])

            selected_accounts = st.multiselect(
                "Select account",
                options=account_options,
                placeholder="Choose one or more accounts",
                key=f"{key_prefix}_accounts",
            )

            if selected_accounts:
                filtered_df = filtered_df[
                    filtered_df["account_name"]
                    .fillna("")
                    .astype(str)
                    .isin(selected_accounts)
                ]

        elif filter_type == "Flow type":
            flow_options = _non_empty_options(filtered_df["flow_type"])

            selected_flows = st.multiselect(
                "Select flow type",
                options=flow_options,
                placeholder="Choose income, expense, transfer, etc.",
                key=f"{key_prefix}_flows",
            )

            if selected_flows:
                filtered_df = filtered_df[
                    filtered_df["flow_type"]
                    .fillna("")
                    .astype(str)
                    .isin(selected_flows)
                ]

        elif filter_type == "Category":
            category_options = _non_empty_options(filtered_df["category"])

            selected_categories = st.multiselect(
                "Select category",
                options=category_options,
                placeholder="Choose one or more categories",
                key=f"{key_prefix}_categories",
            )

            if selected_categories:
                filtered_df = filtered_df[
                    filtered_df["category"]
                    .fillna("")
                    .astype(str)
                    .isin(selected_categories)
                ]

        elif filter_type == "Matched order":
            matched_filter = st.selectbox(
                "Matched order status",
                options=[
                    "All transactions",
                    "Only matched orders",
                    "Only unmatched transactions",
                ],
                key=f"{key_prefix}_matched_order",
            )

            matched_mask = _matched_order_mask(filtered_df)

            if matched_filter == "Only matched orders":
                filtered_df = filtered_df[matched_mask]
            elif matched_filter == "Only unmatched transactions":
                filtered_df = filtered_df[~matched_mask]

        elif filter_type == "Description / order text":
            search_text = st.text_input(
                "Search description or order text",
                placeholder="For example: Amazon, PayPal or Woolworths",
                key=f"{key_prefix}_search_text",
            ).strip()

            if search_text:
                searchable_columns = [
                    "description",
                    "matched_order_description",
                    "matched_order_summary",
                    "matched_order_number",
                    "source_file",
                    "account_name",
                ]

                search_mask = pd.Series(
                    False,
                    index=filtered_df.index,
                    dtype=bool,
                )

                for column in searchable_columns:
                    search_mask |= (
                        filtered_df[column]
                        .fillna("")
                        .astype(str)
                        .str.contains(
                            search_text,
                            case=False,
                            regex=False,
                        )
                    )

                filtered_df = filtered_df[search_mask]

        elif filter_type == "Amount range":
            valid_amounts = filtered_df["amount"].dropna()

            if valid_amounts.empty:
                st.warning("No valid transaction amounts were found.")
            else:
                minimum = float(valid_amounts.min())
                maximum = float(valid_amounts.max())

                if minimum == maximum:
                    st.info(f"All transactions have the same amount: ${minimum:,.2f}")
                else:
                    selected_minimum, selected_maximum = st.slider(
                        "Select amount range",
                        min_value=minimum,
                        max_value=maximum,
                        value=(minimum, maximum),
                        step=1.0,
                        format="$%.2f",
                        key=f"{key_prefix}_amount_range",
                    )

                    filtered_df = filtered_df[
                        filtered_df["amount"].between(
                            selected_minimum,
                            selected_maximum,
                        )
                    ]

    st.caption(
        f"Showing {len(filtered_df):,} of {len(df):,} transactions"
    )

    return filtered_df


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


def show_dashboard():
    st.subheader("Spending Dashboard")

    df = load_transactions()

    if df.empty:
        st.info("No transactions imported yet.")
        return

    df["transaction_date"] = pd.to_datetime(
        df["transaction_date"],
        errors="coerce",
    )

    valid_dates = df["transaction_date"].dropna()

    if valid_dates.empty:
        st.warning("No valid transaction dates were found.")
        return

    date_range = st.date_input(
        "Dashboard date range",
        value=(
            valid_dates.min().date(),
            valid_dates.max().date(),
        ),
        key="dashboard_date_range",
    )

    if not isinstance(date_range, (tuple, list)) or len(date_range) != 2:
        st.info("Select both a start date and an end date.")
        return

    start_date, end_date = date_range
    spending = get_spending_by_category(start_date, end_date)

    if spending.empty:
        st.info("No spending found for this period.")
        return

    spending["category"] = (
        spending["category"]
        .fillna("Uncategorised")
        .astype(str)
    )
    spending["total_amount"] = pd.to_numeric(
        spending["total_amount"],
        errors="coerce",
    ).fillna(0.0)

    total_spending = float(spending["total_amount"].sum())

    if total_spending <= 0:
        st.info("No positive spending found for this period.")
        return

    st.metric("Total spending", f"${total_spending:,.2f}")

    st.markdown("### Spending by category")
    st.dataframe(
        spending,
        width="stretch",
        hide_index=True,
        column_config={
            "category": "Category",
            "total_amount": st.column_config.NumberColumn(
                "Total amount",
                format="$%.2f",
            ),
        },
    )

    spending["percentage"] = (
        spending["total_amount"] / total_spending * 100
    )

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
        chart_df = pd.concat(
            [major_spending, other_row],
            ignore_index=True,
        )
    else:
        chart_df = major_spending

    show_arrow_pie_chart(chart_df, total_spending)


def show_arrow_pie_chart(
    chart_df: pd.DataFrame,
    total_spending: float,
):
    st.markdown("### Spending pie chart")

    if chart_df.empty or total_spending <= 0:
        st.info("There is no spending data to chart.")
        return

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
        category = str(row["category"])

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
    st.pyplot(fig, width="content")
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
        key="credit_card_statement_end_date",
    )

    uploaded_file = st.file_uploader(
        "Upload credit card statement PDF",
        type=["pdf"],
        key="credit_card_pdf_uploader",
    )

    if uploaded_file is None:
        st.info("Upload a PDF credit card statement to begin.")
        return

    if st.button("Extract PDF", key="extract_credit_card_pdf"):
        try:
            saved_path, lines, transactions = extract_transactions_from_pdf(
                uploaded_file,
                statement_end_date,
            )

            st.session_state["pdf_saved_path"] = saved_path
            st.session_state["pdf_lines"] = lines
            st.session_state["pdf_transactions"] = transactions

            st.success(f"PDF saved to NAS: {saved_path}")

        except Exception as error:
            st.error(f"PDF extraction failed: {error}")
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

        st.dataframe(
            transactions,
            width="stretch",
            hide_index=True,
        )

        st.write(f"Detected transactions: {len(transactions)}")

        transaction_dates = pd.to_datetime(
            transactions["transaction_date"],
            errors="coerce",
        )

        future_transactions = transactions[
            transaction_dates.dt.date > pd.Timestamp.today().date()
        ]

        if not future_transactions.empty:
            st.warning(
                "Some extracted transactions are dated in the future. "
                "Please check the statement end date before importing."
            )
            st.dataframe(
                future_transactions,
                width="stretch",
                hide_index=True,
            )

        if st.button(
            "Import extracted transactions",
            key="import_credit_card_transactions",
        ):
            imported, skipped = import_transactions(
                transactions,
                source_file=saved_path,
            )

            st.success(
                f"Imported {imported} transactions. "
                f"Skipped {skipped} duplicates/errors."
            )


def show_transactions_page():
    st.subheader("Transactions")

    df = load_transactions()

    if df.empty:
        st.info("No transactions imported yet.")
        return

    optional_columns = [
        "matched_order_summary",
        "matched_order_description",
        "matched_order_number",
        "account_name",
        "account_type",
        "flow_type",
        "balance_after",
        "source_file",
        "description",
        "category",
    ]

    for column in optional_columns:
        if column not in df.columns:
            df[column] = None

    df["transaction_date"] = pd.to_datetime(
        df["transaction_date"],
        errors="coerce",
    )
    df["amount"] = pd.to_numeric(
        df["amount"],
        errors="coerce",
    ).fillna(0.0)

    display_df = apply_transaction_filter(
        df,
        key_prefix="transaction_page",
    )

    display_df = display_df.sort_values(
        by=["transaction_date", "id"],
        ascending=[False, False],
        na_position="last",
    )

    st.markdown("### Transaction results")

    result_col1, result_col2, result_col3 = st.columns(3)

    with result_col1:
        st.metric("Rows shown", f"{len(display_df):,}")

    normalised_flows = (
        display_df["flow_type"]
        .fillna("")
        .astype(str)
        .str.lower()
    )

    with result_col2:
        income_total = display_df.loc[
            normalised_flows.eq("income"),
            "amount",
        ].abs().sum()
        st.metric("Income shown", f"${income_total:,.2f}")

    with result_col3:
        expense_total = display_df.loc[
            normalised_flows.eq("expense"),
            "amount",
        ].abs().sum()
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
        column
        for column in default_columns
        if column in display_df.columns
    ]

    with st.expander("Display options"):
        selected_columns = st.multiselect(
            "Columns to display",
            options=available_columns,
            default=available_columns,
            key="transaction_display_columns",
        )

    if selected_columns:
        st.dataframe(
            display_df[selected_columns],
            width="stretch",
            hide_index=True,
            column_config={
                "amount": st.column_config.NumberColumn(
                    "Amount",
                    format="$%.2f",
                ),
                "balance_after": st.column_config.NumberColumn(
                    "Balance after",
                    format="$%.2f",
                ),
                "transaction_date": st.column_config.DatetimeColumn(
                    "Transaction date",
                    format="DD MMM YYYY",
                ),
            },
        )
    else:
        st.warning("Please select at least one column to display.")

    with st.expander("View matched order detail"):
        matched_df = display_df[_matched_order_mask(display_df)].copy()

        if matched_df.empty:
            st.info("No matched online orders in the current results.")
        else:
            selected_transaction_id = st.selectbox(
                "Select matched transaction",
                options=matched_df["id"].tolist(),
                format_func=lambda transaction_id: format_transaction_option(
                    matched_df,
                    transaction_id,
                ),
                key="matched_transaction_detail",
            )

            selected_row = matched_df[
                matched_df["id"] == selected_transaction_id
            ].iloc[0]

            st.write("**Credit card description**")
            st.write(selected_row["description"] or "Not available")

            st.write("**Matched order summary**")
            st.write(selected_row["matched_order_summary"] or "Not available")

            st.write("**Matched order description**")
            st.text(
                str(selected_row["matched_order_description"])
                if pd.notna(selected_row["matched_order_description"])
                else "Not available"
            )

            if pd.notna(selected_row["matched_order_number"]):
                order_number = str(
                    selected_row["matched_order_number"]
                ).strip()

                if order_number:
                    st.write("**Matched order number**")
                    st.text(order_number)

    with st.expander("Change transaction category"):
        transaction_id = st.number_input(
            "Transaction ID",
            min_value=1,
            step=1,
            key="category_transaction_id",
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
            options=category_edit_options,
            key="category_new_value",
        )

        if st.button(
            "Update category",
            key="update_transaction_category_button",
        ):
            try:
                update_transaction_category(
                    int(transaction_id),
                    new_category,
                )
                st.success("Category updated.")
                st.rerun()
            except Exception as error:
                st.error(f"Category update failed: {error}")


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
        key="saving_account_name",
    )

    statement_end_date = st.date_input(
        "Statement end date",
        value=pd.Timestamp.today().date(),
        key="bank_statement_end_date",
    )

    amount_format_label = st.selectbox(
        "PDF amount format",
        options=[
            "Transaction amount + balance at end of line",
            "Transaction amount only at end of line",
        ],
        key="bank_pdf_amount_format",
    )

    amount_format = (
        "transaction_plus_balance"
        if amount_format_label
        == "Transaction amount + balance at end of line"
        else "transaction_only"
    )

    rows_order_label = st.selectbox(
        "PDF transaction order",
        options=[
            "Oldest first",
            "Newest first",
        ],
        key="bank_pdf_rows_order",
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

    if st.button(
        "Extract Saving Account PDF",
        key="extract_saving_account_pdf",
    ):
        try:
            saved_path, lines, transactions = (
                extract_bank_transactions_from_pdf(
                    uploaded_file=uploaded_file,
                    statement_end_date=statement_end_date,
                    account_name=account_name,
                    amount_format=amount_format,
                    rows_order=rows_order,
                )
            )

            st.session_state["bank_pdf_saved_path"] = saved_path
            st.session_state["bank_pdf_lines"] = lines
            st.session_state["bank_pdf_transactions"] = transactions

            st.success(f"PDF saved to NAS: {saved_path}")

        except Exception as error:
            st.error(f"Bank PDF extraction failed: {error}")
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
            column
            for column in preview_columns
            if column in transactions.columns
        ]

        st.dataframe(
            transactions[existing_columns],
            width="stretch",
            hide_index=True,
        )

        st.write(f"Detected transactions: {len(transactions)}")

        unknown_df = transactions[
            transactions["flow_type"].fillna("").eq("unknown")
        ]

        if not unknown_df.empty:
            st.warning(
                f"{len(unknown_df)} transactions have unknown flow type. "
                "They will still import, but you may need to categorise them later."
            )

        income_total = transactions.loc[
            transactions["flow_type"].fillna("").eq("income"),
            "amount",
        ].sum()

        expense_total = transactions.loc[
            transactions["flow_type"].fillna("").eq("expense"),
            "amount",
        ].sum()

        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric("Detected income", f"${income_total:,.2f}")

        with col2:
            st.metric("Detected expense", f"${expense_total:,.2f}")

        with col3:
            st.metric("Unknown rows", len(unknown_df))

        if st.button(
            "Import saving account transactions",
            key="import_saving_account_transactions",
        ):
            imported, skipped = import_bank_transactions(
                transactions,
                source_file=saved_path,
            )

            st.success(
                f"Imported {imported} transactions. "
                f"Skipped {skipped} duplicates/errors."
            )


def format_transaction_option(
    df: pd.DataFrame,
    transaction_id: int,
) -> str:
    row = df[df["id"] == transaction_id].iloc[0]

    transaction_date = row["transaction_date"]

    if pd.notna(transaction_date):
        date_text = pd.Timestamp(transaction_date).strftime("%d %b %Y")
    else:
        date_text = "No date"

    amount = float(row["amount"])
    description = str(row["description"])[:80]

    return (
        f"Transaction ID {transaction_id} | "
        f"{date_text} | "
        f"${amount:,.2f} | "
        f"{description}"
    )
