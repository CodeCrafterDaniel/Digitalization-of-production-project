
from datetime import datetime, timezone

import pandas as pd


STATUS_THRESHOLDS = {
    "excellent": 95,
    "satisfactory": 80,
}

COMPLETENESS_CHECKS = {
    "active_slice_has_rows",
    "actual_output_present",
    "business_key_complete",
    "incident_date_present",
    "plan_available",
    "required_sensor_fields",
}

CONSISTENCY_CHECKS = {
    "source_row_count",
    "repair_asset_exists",
    "attention_without_asset",
}


def get_status(score):
    if score >= STATUS_THRESHOLDS["excellent"]:
        return "Отлично"
    if score >= STATUS_THRESHOLDS["satisfactory"]:
        return "Удовлетворительно"
    return "Критично"


def get_check_category(check_name):
    if check_name in COMPLETENESS_CHECKS:
        return "Полнота"

    if (
        check_name.startswith("reference_")
        or check_name in CONSISTENCY_CHECKS
    ):
        return "Согласованность"

    return "Валидность"


def calculate_quality_metrics(df):
    metrics = {}

    for category in ("Полнота", "Валидность", "Согласованность"):
        category_df = df[
            df["check_name"].apply(get_check_category) == category
        ]

        total = len(category_df)
        successful = (category_df["status"] == "Success").sum()

        score = 100 * successful / total if total else 0

        metrics[category] = {
            "score": round(score, 1),
            "status": get_status(score),
            "total": total,
            "successful": int(successful),
        }

    
    if df.empty or "checked_at_ms" not in df.columns:
        checked_at = None
        age_days = None
    else:
        latest_check = pd.to_numeric(
            df["checked_at_ms"], errors="coerce"
        ).max()

        if pd.isna(latest_check):
            checked_at = None
            age_days = None
        else:
            checked_at = datetime.fromtimestamp(
                latest_check / 1000,
                tz=timezone.utc,
            )

            age_days = max(
                0,
                (datetime.now(timezone.utc) - checked_at).total_seconds()
                / 86400,
            )

    if age_days is None:
        freshness_status = "Критично"
        freshness_score = 0
    elif age_days <= 14:
        freshness_status = "Отлично"
        freshness_score = 100
    elif age_days <= 28:
        freshness_status = "Удовлетворительно"
        freshness_score = 90
    else:
        freshness_status = "Критично"
        freshness_score = 70

    metrics["Свежесть"] = {
        "score": freshness_score,
        "status": freshness_status,
        "age_days": round(age_days, 1) if age_days is not None else None,
        "updated_at": (
            checked_at.astimezone().strftime("%d.%m.%Y %H:%M")
            if checked_at is not None
            else None
        ),
    }

    return metrics
