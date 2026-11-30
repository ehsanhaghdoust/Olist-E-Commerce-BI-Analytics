from streamlit import multiselect
import json
from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# -----------------------------------------------------------------------------
# PAGE CONFIGURATION
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="Olist E-Commerce BI & Statistical Analytics",
    page_icon="📊",
    layout="wide",
)

# -----------------------------------------------------------------------------
# DATA LOADING (CACHED)
# -----------------------------------------------------------------------------
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"


@st.cache_data
def load_orders() -> pd.DataFrame:
    df = pd.read_parquet(DATA_DIR / "orders_analytical.parquet")
    df["order_purchase_timestamp"] = pd.to_datetime(df["order_purchase_timestamp"])
    df["order_month"] = df["order_purchase_timestamp"].dt.to_period("M").dt.to_timestamp()
    df["is_late"] = df["delivery_delay_days"] > 0
    return df


@st.cache_data
def load_cohorts() -> pd.DataFrame:
    return pd.read_parquet(DATA_DIR / "cohort_retention.parquet")


@st.cache_data
def load_stats() -> dict:
    with open(DATA_DIR / "stats_summary.json", encoding="utf-8") as f:
        return json.load(f)


orders_df = load_orders()
cohorts_df = load_cohorts()
stats_data = load_stats()

# -----------------------------------------------------------------------------
# SIDEBAR FILTERS
# -----------------------------------------------------------------------------
st.sidebar.header("Filter Data")

min_date = orders_df["order_purchase_timestamp"].min().date()
max_date = orders_df["order_purchase_timestamp"].max().date()

date_range = st.sidebar.date_input(
    "Purchase Date Range", 
    value=(min_date, max_date), 
    min_value=min_date, 
    max_value=max_date,
)

all_states = sorted(orders_df["customer_state"].dropna().unique())
selected_states = st.sidebar.multiselect( label= "Customer State (leave empty for all)",options= all_states, default=[])

