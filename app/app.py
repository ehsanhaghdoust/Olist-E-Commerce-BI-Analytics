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
selected_states = st.sidebar.multiselect(
    "Customer State (leave empty for all)",
    options=all_states,
    default=[],
)

all_payments = sorted(
    [p for p in orders_df["main_payment_type"].dropna().unique() if p != "not_defined"]
)
selected_payments = st.sidebar.multiselect(
    "Payment Method",
    options=all_payments,
    default=all_payments,
)

# Apply filters safely
if isinstance(date_range, tuple) and len(date_range) == 2:
    start_dt, end_dt = pd.to_datetime(date_range[0]), pd.to_datetime(date_range[1]) + pd.Timedelta(days=1)
else:
    start_dt, end_dt = pd.to_datetime(min_date), pd.to_datetime(max_date) + pd.Timedelta(days=1)

filtered = orders_df[
    (orders_df["order_purchase_timestamp"] >= start_dt)
    & (orders_df["order_purchase_timestamp"] < end_dt)
    & (orders_df["main_payment_type"].isin(selected_payments))
].copy()

if selected_states:
    filtered = filtered[filtered["customer_state"].isin(selected_states)]

# -----------------------------------------------------------------------------
# HEADER & TOP-LEVEL KPI CARDS
# -----------------------------------------------------------------------------
st.title("📊 E-Commerce Operations, Cohort Retention & Statistical BI")
st.caption(
    "End-to-end analytics pipeline built with DuckDB (OLAP SQL), ZSTD Parquet, "
    "SciPy non-parametric hypothesis testing, and Plotly."
)

valid_rev = filtered[~filtered["order_status"].isin(["canceled", "unavailable"])]
delivered_only = filtered[filtered["order_status"] == "delivered"]

total_orders = len(filtered)
total_gmv = valid_rev["total_payment_value"].sum()
aov = valid_rev["total_payment_value"].mean() if len(valid_rev) > 0 else 0.0
late_rate = delivered_only["is_late"].mean() * 100 if len(delivered_only) > 0 else 0.0
avg_rating = filtered["review_score"].mean() if filtered["review_score"].notna().any() else 0.0

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Total Orders", f"{total_orders:,}")
col2.metric("Realized GMV (BRL)", f"R$ {total_gmv:,.0f}")
col3.metric("Avg Order Value", f"R$ {aov:,.2f}")
col4.metric("Late Delivery Rate", f"{late_rate:.1f}%")
col5.metric("Avg Review Score", f"{avg_rating:.2f} / 5.0")

st.divider()

# -----------------------------------------------------------------------------
# INTERACTIVE TABS
# -----------------------------------------------------------------------------
tab1, tab2, tab3, tab4 = st.tabs([
    "📈 Revenue & Category Trends",
    "🚚 Logistics & Review Impact",
    "🔄 Cohort Retention Matrix",
    "🧪 Statistical Hypothesis Tests",
])

# === TAB 1: REVENUE & CATEGORIES ===
with tab1:
    c1, c2 = st.columns([3, 2])

    with c1:
        st.subheader("Monthly GMV & 3-Month Rolling Average")
        monthly = (
            valid_rev.groupby("order_month", as_index=False)
            .agg(gmv=("total_payment_value", "sum"), orders=("order_id", "count"))
            .sort_values("order_month")
        )
        monthly["rolling_3m"] = monthly["gmv"].rolling(3, min_periods=1).mean()

        fig_rev = go.Figure()
        fig_rev.add_trace(
            go.Bar(
                x=monthly["order_month"],
                y=monthly["gmv"],
                name="Monthly GMV (BRL)",
                marker_color="#4C78A8",
                opacity=0.75,
            )
        )
        fig_rev.add_trace(
            go.Scatter(
                x=monthly["order_month"],
                y=monthly["rolling_3m"],
                name="3-Month Rolling Avg",
                line=dict(color="#F58518", width=3),
            )
        )
        fig_rev.update_layout(height=400, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified")
        st.plotly_chart(fig_rev, use_container_width=True)

    with c2:
        st.subheader("Top 10 Product Categories by GMV")
        top_cats = (
            valid_rev.groupby("main_category", as_index=False)["total_payment_value"]
            .sum()
            .nlargest(10, "total_payment_value")
            .sort_values("total_payment_value", ascending=True)
        )
        fig_cat = px.bar(
            top_cats,
            x="total_payment_value",
            y="main_category",
            orientation="h",
            labels={"total_payment_value": "GMV (BRL)", "main_category": "Category"},
            color_discrete_sequence=["#2E91E5"],
        )
        fig_cat.update_layout(height=400, margin=dict(l=10, r=10, t=30, b=10))
        st.plotly_chart(fig_cat, use_container_width=True)

# === TAB 2: LOGISTICS & REVIEW IMPACT ===
with tab2:
    c1, c2 = st.columns(2)

    with c1:
        st.subheader("Customer Rating by Delivery Delay Tier")
        log_df = delivered_only.dropna(subset=["delivery_delay_days", "review_score"]).copy()

        def bucket_delay(d):
            if d <= -5:
                return "1. Early (5+ days)"
            elif d <= 0:
                return "2. On-Time (0–4d early)"
            elif d <= 5:
                return "3. Slightly Late (1–5d)"
            elif d <= 14:
                return "4. Late (6–14d)"
            return "5. Severely Late (15+d)"

        log_df["delay_tier"] = log_df["delivery_delay_days"].apply(bucket_delay)
        tier_summary = (
            log_df.groupby("delay_tier", as_index=False)
            .agg(
                avg_score=("review_score", "mean"),
                orders=("order_id", "count"),
            )
            .sort_values("delay_tier")
        )
        fig_delay = px.bar(
            tier_summary,
            x="delay_tier",
            y="avg_score",
            text=tier_summary["avg_score"].round(2),
            color="avg_score",
            color_continuous_scale="RdYlGn",
            range_color=[1.5, 4.5],
            labels={"delay_tier": "Delivery Status", "avg_score": "Mean Review Score (1–5)"},
        )
        fig_delay.update_traces(textposition="outside")
        fig_delay.update_layout(height=400, yaxis_range=[0, 5.2], coloraxis_showscale=False)
        st.plotly_chart(fig_delay, use_container_width=True)

    with c2:
        st.subheader("Late Delivery Rate by Top 12 States (by Volume)")
        state_stats = (
            delivered_only.groupby("customer_state", as_index=False)
            .agg(orders=("order_id", "count"), late_pct=("is_late", lambda s: s.mean() * 100))
            .nlargest(12, "orders")
            .sort_values("late_pct", ascending=True)
        )
        fig_state = px.bar(
            state_stats,
            x="late_pct",
            y="customer_state",
            orientation="h",
            text=state_stats["late_pct"].round(1).astype(str) + "%",
            labels={"late_pct": "Late Deliveries (%)", "customer_state": "State"},
            color_discrete_sequence=["#E45756"],
        )
        fig_state.update_traces(textposition="outside")
        fig_state.update_layout(height=400)
        st.plotly_chart(fig_state, use_container_width=True)

# === TAB 3: COHORT RETENTION ===
with tab3:
    st.subheader("Monthly Customer Cohort Retention Heatmap (%)")
    st.caption(
        "Tracks unique buyers (`customer_unique_id`) returning in subsequent months after their first delivered order."
    )

    cohorts_plot = cohorts_df.copy()
    cohorts_plot["cohort_label"] = pd.to_datetime(cohorts_plot["cohort_month"]).dt.strftime("%Y-%m")
    pivot_ret = cohorts_plot.pivot(index="cohort_label", columns="month_number", values="retention_pct")

    # Exclude Month 0 (always 100%) so subtle repeat-purchase differences (0.2% - 1.5%) are clearly visible
    pivot_after_m0 = pivot_ret.drop(columns=[0], errors="ignore")

    fig_cohort = px.imshow(
        pivot_after_m0,
        text_auto=".2f",
        aspect="auto",
        color_continuous_scale="Blues",
        labels=dict(x="Months Since First Purchase", y="Acquisition Cohort", color="Retention (%)"),
    )
    fig_cohort.update_layout(height=520)
    st.plotly_chart(fig_cohort, use_container_width=True)

# === TAB 4: STATISTICAL HYPOTHESIS TESTS ===
with tab4:
    st.subheader("SciPy Non-Parametric Hypothesis Testing & Effect Sizes")
    st.caption("Pre-computed in `notebooks/01_eda_and_stats.ipynb` across the full dataset.")

    t1 = stats_data["delivery_delay_vs_reviews"]
    t2 = stats_data["payment_method_vs_cancellation"]
    t3 = stats_data["installments_vs_order_value"]

    col_a, col_b, col_c = st.columns(3)

    with col_a:
        st.markdown("#### 1️⃣ Delivery Delay vs. Reviews")
        st.info(f"**{t1['test_name']}**")
        st.metric(
            "Mean Rating Drop (Late vs. On-Time)",
            f"{t1['late_mean']} ★",
            delta=f"{round(t1['late_mean'] - t1['on_time_mean'], 2)} ★ vs On-Time ({t1['on_time_mean']} ★)",
        )
        st.write(f"- **Median Score:** {t1['on_time_median']} ★ (On-Time) vs. **{t1['late_median']} ★** (Late)")
        st.write(f"- **Effect Size ({t1['effect_size_name']}):** `{t1['effect_size']}` (Large)")
        st.write(f"- **p-value:** `< 1e-16` (`{t1['p_value']}`)")
        st.success(t1["takeaway"])

    with col_b:
        st.markdown("#### 2️⃣ Payment Method vs. Cancellations")
        st.info(f"**{t2['test_name']}**")
        cancel_df = pd.DataFrame(
            list(t2["cancel_rates_pct"].items()), columns=["Payment Method", "Cancel Rate (%)"]
        ).sort_values("Cancel Rate (%)", ascending=False)
        fig_cancel = px.bar(
            cancel_df,
            x="Payment Method",
            y="Cancel Rate (%)",
            text="Cancel Rate (%)",
            color_discrete_sequence=["#E45756"],
        )
        fig_cancel.update_traces(textposition="outside")
        fig_cancel.update_layout(height=230, margin=dict(l=5, r=5, t=10, b=5), yaxis_range=[0, 3.4])
        st.plotly_chart(fig_cancel, use_container_width=True)
        st.write(f"- **Chi-Square:** `{t2['chi2_statistic']}` (dof={t2['degrees_of_freedom']}), **Cramér's V:** `{t2['effect_size']}`")
        st.success(t2["takeaway"])

    with col_c:
        st.markdown("#### 3️⃣ Installments vs. Order Value")
        st.info(f"**{t3['test_name']}**")
        st.metric(
            "Installment (2x+) Mean Spend Uplift",
            f"R$ {t3['installment_pay_mean_brl']:.2f}",
            delta=f"+R$ {t3['mean_uplift_brl']:.2f} vs 1x Pay (R$ {t3['single_pay_mean_brl']:.2f})",
        )
        st.write(f"- **95% Welch CI:** `[R$ {t3['ci_95_low_brl']}, R$ {t3['ci_95_high_brl']}]`")
        st.write(f"- **Median Spend:** R$ {t3['single_pay_median_brl']} (1x) vs. **R$ {t3['installment_pay_median_brl']}** (2x+)")
        st.success(t3["takeaway"])