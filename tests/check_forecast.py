"""Reconcile 14-day scores and event linkage against the active Track A load."""

from datetime import date

import pandas as pd

from views.forecast import risk_chart
from views.repair_data import repair_sources
from views.forecast_data import (
    THRESHOLD, assessable, asset_forecasts, forecast_days, forecast_monitors,
    forecast_sources, matching_failures, model_risk,
)


def main():
    line = ("9011", "EXT-02")
    interval = date(2026, 10, 1), date(2026, 12, 31)
    scores, outcomes = forecast_sources()
    risk = model_risk(scores)
    valid = risk[assessable(risk)]
    assert len(scores) == 55_200 and len(risk) == 52_992 and len(valid) == 52_672
    assert not risk.duplicated(["asset_code", "measured_at"]).any()
    assert risk.asset_code.nunique() == 24
    assert set(risk.asset_code) == set(repair_sources()[0].asset_code)
    assert len(outcomes) == 1
    assert set(valid.loc[valid.value.ge(THRESHOLD), "asset_code"]) == {"E-204", "P-222", "E-401"}

    rows = asset_forecasts("E-204", interval)
    event = outcomes.iloc[0]
    assert event.occurred_at == pd.Timestamp("2026-11-21 14:30")
    before = rows.loc[rows.measured_at.eq("2026-11-21 13:00")].iloc[0]
    after = rows.loc[rows.measured_at.eq("2026-11-21 14:00")].iloc[0]
    assert before.value == .396 and before.available_at == pd.Timestamp("2026-11-21 13:33")
    assert after.value == .4 and after.available_at > event.occurred_at
    assert matching_failures(before, outcomes, pd.Timestamp("2026-11-22")).repair_id.tolist() == ["510004"]
    assert matching_failures(before, outcomes, pd.Timestamp("2026-11-21")).empty
    assert matching_failures(after, outcomes, pd.Timestamp("2026-11-22")).empty
    candidates = rows[rows.usable & rows.available_at.lt(event.occurred_at)
                      & rows.horizon_end.ge(event.occurred_at) & rows.value.ge(THRESHOLD)]
    assert candidates.iloc[0].available_at == pd.Timestamp("2026-11-08 03:10")

    daily = forecast_days(line, interval)
    assert daily.status.value_counts().to_dict() == {"normal": 794, "watch": 24, "unknown": 9, "critical": 1}
    assert forecast_days(("9011", "EXT-01"), interval).empty
    assert asset_forecasts("E-204", (date(2026, 9, 20), date(2026, 9, 22))).empty
    assert len(forecast_monitors(before.version, before.deploy_id, pd.Timestamp("2027-01-01"))) == 460
    assert len(risk_chart(rows, outcomes, interval).to_dict()["layer"]) == 3
    assert len(risk_chart(rows.head(24), outcomes.iloc[0:0], (interval[0], interval[0])).to_dict()["layer"]) == 3
    print("Forecast OK")


if __name__ == "__main__":
    main()
