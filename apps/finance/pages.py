import streamlit as st

from apps.finance.finance_pages import show_finance_page as show_money_page
from apps.finance.shopping_pages import show_shopping_page


def show_finance_page():
    st.title("Finance")
    st.caption(
        "Money management, credit card statements, online orders, "
        "Gmail invoice scanner, and future transaction matching."
    )

    tab1, tab2 = st.tabs(
        [
            "Money",
            "Online Orders",
        ]
    )

    with tab1:
        show_money_page()

    with tab2:
        show_shopping_page()
