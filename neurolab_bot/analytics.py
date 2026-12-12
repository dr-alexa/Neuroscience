import io
import math
from typing import Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

PLOT_SERIES = [
    ("stroop", "mean_rt_ms", "Струп: время реакции, мс"),
    ("digit", "max_span", "Объём цифр"),
    ("nback", "accuracy", "2-back: точность, %"),
]


def build_plot(df: pd.DataFrame) -> Optional[bytes]:
    series = [
        s for s in PLOT_SERIES if len(df[(df.test_type == s[0]) & (df.metric == s[1])]) >= 2
    ]
    if not series:
        return None
    fig, axes = plt.subplots(len(series), 1, figsize=(7, 3 * len(series)), squeeze=False)
    for ax, (test, metric, title) in zip(axes[:, 0], series):
        part = df[(df.test_type == test) & (df.metric == metric)]
        ax.plot(part["finished_at"], part["value"], marker="o")
        ax.set_title(title)
        ax.grid(alpha=0.3)
    fig.autofmt_xdate()
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130)
    plt.close(fig)
    return buf.getvalue()


def sleep_insights(results: pd.DataFrame, logs: pd.DataFrame) -> Optional[dict]:
    """Корреляции дневных показателей Струпа с дневником. Нужно >= 5 общих дней."""
    rt = results[(results.test_type == "stroop") & (results.metric == "mean_rt_ms")].copy()
    if rt.empty or logs.empty:
        return None
    rt["day"] = pd.to_datetime(rt["finished_at"]).dt.date
    daily = rt.groupby("day", as_index=False)["value"].mean()
    merged = pd.merge(daily, logs, on="day")
    if len(merged) < 5:
        return None
    return {
        "n": len(merged),
        "sleep": merged["value"].corr(merged["sleep_hours"]),
        "caffeine": merged["value"].corr(merged["caffeine_cups"]),
        "mood": merged["value"].corr(merged["mood"]),
    }


def experiment_stats(df: pd.DataFrame) -> dict:
    """Сравнение групп A и B.

    Единица анализа: участник (среднее по его прохождениям), чтобы не завышать
    выборку повторными замерами одного человека. Критерий: t-тест Уэлча.
    """
    per = df.groupby(["pid", "group"], as_index=False)["value"].mean()
    out: dict = {"groups": {}}
    for g in ("A", "B"):
        v = per[per.group == g]["value"]
        out["groups"][g] = {
            "n": int(v.count()),
            "mean": float(v.mean()) if len(v) else None,
            "sd": float(v.std(ddof=1)) if len(v) > 1 else None,
        }
    a = per[per.group == "A"]["value"]
    b = per[per.group == "B"]["value"]
    if len(a) >= 3 and len(b) >= 3:
        out["diff"] = float(b.mean() - a.mean())
        pooled = math.sqrt(
            ((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2)
        )
        if pooled > 0:
            out["d"] = out["diff"] / pooled
        try:
            from scipy import stats

            t, p = stats.ttest_ind(b, a, equal_var=False)
            if not (math.isnan(t) or math.isnan(p)):
                out["t"], out["p"] = float(t), float(p)
        except ImportError:
            pass
    return out
