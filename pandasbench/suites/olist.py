"""Olist e-commerce suite: the answer key.

Every expected value is computed here with pandas, independently of the agent. Cases in
cases/olist.json refer to these values by key name, so changing a definition happens in
one place. The dataset itself is not part of this repository: download the Brazilian
E-Commerce Public Dataset by Olist (Kaggle) and check its license before redistributing.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

TABLES = (
    "customers",
    "orders",
    "order_items",
    "order_payments",
    "order_reviews",
    "products",
    "sellers",
)


def table_path(data_dir: Path | str, table: str) -> Path:
    return Path(data_dir) / f"olist_{table}_dataset.csv"


def missing_files(data_dir: Path | str) -> list[str]:
    return [table_path(data_dir, t).name for t in TABLES if not table_path(data_dir, t).is_file()]


def _read(data_dir: Path | str, table: str) -> pd.DataFrame:
    return pd.read_csv(table_path(data_dir, table))


def compute_keys(data_dir: Path | str) -> dict[str, Any]:
    """Ground truth for every case. Definitions match the wording of the questions."""
    customers = _read(data_dir, "customers")
    orders = _read(data_dir, "orders")
    items = _read(data_dir, "order_items")
    pay = _read(data_dir, "order_payments")
    reviews = _read(data_dir, "order_reviews")
    products = _read(data_dir, "products")
    sellers = _read(data_dir, "sellers")

    keys: dict[str, Any] = {}

    # basic
    delivered_mask = orders.order_status == "delivered"
    keys["orders_total"] = int(len(orders))
    keys["orders_delivered"] = int(delivered_mask.sum())
    keys["customers_unique"] = int(customers.customer_unique_id.nunique())
    keys["payments_total"] = float(pay.payment_value.sum())
    keys["sellers_total"] = int(sellers.seller_id.nunique())
    keys["reviews_avg"] = float(reviews.review_score.mean())

    # group-by
    by_type = pay.groupby("payment_type").payment_value.sum().sort_values(ascending=False)
    keys["top_payment_type"] = str(by_type.index[0])
    keys["top_payment_total"] = float(by_type.iloc[0])

    with_cat = items.merge(products[["product_id", "product_category_name"]], on="product_id")
    cat_counts = with_cat.product_category_name.value_counts()
    keys["top3_categories"] = [str(c) for c in cat_counts.index[:3]]
    keys["top3_counts"] = [int(v) for v in cat_counts.iloc[:3]]

    with_state = orders.merge(customers[["customer_id", "customer_state"]], on="customer_id")
    state_counts = with_state.customer_state.value_counts()
    keys["top_state"] = str(state_counts.index[0])
    keys["top_state_orders"] = int(state_counts.iloc[0])
    keys["top5_states"] = [str(s) for s in state_counts.index[:5]]
    keys["top5_state_counts"] = [int(v) for v in state_counts.iloc[:5]]

    months = pd.to_datetime(orders.order_purchase_timestamp).dt.to_period("M").value_counts()
    peak = months.idxmax()
    keys["peak_month_variants"] = [str(peak), peak.strftime("%B %Y"), peak.strftime("%b %Y")]
    keys["peak_month_orders"] = int(months.max())

    # joins and derived metrics
    deliv = orders[delivered_mask].dropna(
        subset=["order_delivered_customer_date", "order_estimated_delivery_date"]
    ).copy()
    deliv["late"] = pd.to_datetime(deliv.order_delivered_customer_date) > pd.to_datetime(
        deliv.order_estimated_delivery_date
    )
    latest_review = (
        reviews.sort_values("review_creation_date")
        .drop_duplicates("order_id", keep="last")[["order_id", "review_score"]]
    )
    joined = deliv.merge(latest_review, on="order_id")
    keys["late_avg_review"] = float(joined[joined.late].review_score.mean())
    keys["ontime_avg_review"] = float(joined[~joined.late].review_score.mean())
    keys["late_rate_pct"] = float(deliv.late.mean() * 100)

    got = orders[delivered_mask & orders.order_delivered_customer_date.notna()]
    days = (
        pd.to_datetime(got.order_delivered_customer_date) - pd.to_datetime(got.order_purchase_timestamp)
    ).dt.total_seconds() / 86400
    keys["delivery_days_avg"] = float(days.mean())

    keys["items_per_order"] = float(items.groupby("order_id").size().mean())

    revenue = with_cat.groupby("product_category_name").price.sum().sort_values(ascending=False)
    keys["top_rev_category"] = str(revenue.index[0])
    keys["top_rev_total"] = float(revenue.iloc[0])

    keys["credit_card_pct"] = float((pay.payment_type == "credit_card").mean() * 100)

    # data quality
    keys["dup_review_ids"] = int(reviews.duplicated(subset=["review_id"]).sum())
    keys["delivered_missing_date"] = int(
        (delivered_mask & orders.order_delivered_customer_date.isna()).sum()
    )
    keys["products_null_category"] = int(products.product_category_name.isna().sum())

    return keys
