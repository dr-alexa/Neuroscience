import datetime as dt

import numpy as np
import pandas as pd

from analytics import build_plot, experiment_stats, sleep_insights


def _experiment_df(effect: float) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    rows = []
    for pid in range(1, 13):
        group = "A" if pid % 2 else "B"
        base = 600 + (effect if group == "B" else 0)
        for k in range(4):
            rows.append((pid, group, pd.Timestamp("2026-12-01") + pd.Timedelta(days=k), base + rng.normal(0, 20)))
    return pd.DataFrame(rows, columns=["pid", "group", "finished_at", "value"])


def test_experiment_stats_detects_difference():
    st = experiment_stats(_experiment_df(-40))
    assert st["groups"]["A"]["n"] == 6 and st["groups"]["B"]["n"] == 6
    assert st["diff"] < -20
    assert st["p"] < 0.05


def test_experiment_stats_needs_three_per_group():
    st = experiment_stats(_experiment_df(-40).query("pid <= 4"))
    assert "diff" not in st


def test_build_plot_returns_png():
    rows = [(pd.Timestamp("2026-12-01") + pd.Timedelta(days=d), "stroop", "mean_rt_ms", 600 + d) for d in range(3)]
    png = build_plot(pd.DataFrame(rows, columns=["finished_at", "test_type", "metric", "value"]))
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n"


def test_sleep_insights_needs_five_days():
    days = [dt.date(2026, 12, 1) + dt.timedelta(d) for d in range(6)]
    results = pd.DataFrame(
        [(dt.datetime.combine(d, dt.time(10)), "stroop", "mean_rt_ms", 600.0 + i * 5) for i, d in enumerate(days)],
        columns=["finished_at", "test_type", "metric", "value"],
    )
    logs = pd.DataFrame(
        [(d, 6.0 + i * 0.3, i % 3, 3) for i, d in enumerate(days)],
        columns=["day", "sleep_hours", "caffeine_cups", "mood"],
    )
    assert sleep_insights(results, logs)["n"] == 6
    assert sleep_insights(results, logs.head(3)) is None
