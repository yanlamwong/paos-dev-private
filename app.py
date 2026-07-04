import streamlit as st

from core.database import init_db

from apps.finance.pages import show_finance_page
from apps.travel.pages import show_travel_page
from apps.health.pages import show_health_page
from apps.home.pages import show_home_page
from apps.knowledge.pages import show_knowledge_page


st.set_page_config(
    page_title="PAOS",
    page_icon="🧠",
    layout="wide",
)

init_db()

st.sidebar.title("PAOS")
st.sidebar.caption("Personal AI Operating System")

module = st.sidebar.radio(
    "Modules",
    [
        "Finance",
        "Travel",
        "Health",
        "Home",
        "Knowledge",
    ],
)

if module == "Finance":
    show_finance_page()

elif module == "Travel":
    show_travel_page()

elif module == "Health":
    show_health_page()

elif module == "Home":
    show_home_page()

elif module == "Knowledge":
    show_knowledge_page()
