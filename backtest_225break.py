from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


INPUT = Path("N225minif_2026.xlsx")
OUT_DIR = Path("outputs")
OUT_DIR.mkdir(exist_ok=True)


INDICATORS = [
    "ret_1w",
    "ret_4w",
    "ma20_slope",
    "ma50_slope",
    "close_vs_ma20",
    "rsi14",
    "atr14_pct",
    "range2_atr",
    "vol20_pct",
    "week_of_month",
]


@dataclass
class Perf:
    n: int
    total_points: float
    avg_points: float
    win_rate: float
    profit_factor: float
    max_drawdown: float
    sharpe_weekly: float
    exposure: float


def second_friday(year: int, month: int) -> pd.Timestamp:
    d = pd.Timestamp(year=year, month=month, day=1)
    first_friday = d + pd.offsets.Week(weekday=4)
    if first_friday.month != month:
        first_friday = first_friday + pd.offsets.Week(weekday=4)
    return first_friday + pd.Timedelta(days=7)


def add_indicators(daily: pd.DataFrame) -> pd.DataFrame:
    df = daily.copy()
    df["prev_close"] = df["終値"].shift(1)
    tr = pd.concat(
        [
            df["高値"] - df["安値"],
            (df["高値"] - df["prev_close"]).abs(),
            (df["安値"] - df["prev_close"]).abs(),
        ],
        axis=1,
    ).max(axis=1)
    df["atr14"] = tr.rolling(14).mean()
    delta = df["終値"].diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    df["rsi14"] = 100 - (100 / (1 + rs))
    df["ma20"] = df["終値"].rolling(20).mean()
    df["ma50"] = df["終値"].rolling(50).mean()
    df["ret_1w"] = df["終値"].pct_change(5)
    df["ret_4w"] = df["終値"].pct_change(20)
    df["ma20_slope"] = df["ma20"].pct_change(5)
    df["ma50_slope"] = df["ma50"].pct_change(10)
    df["close_vs_ma20"] = df["終値"] / df["ma20"] - 1
    df["atr14_pct"] = df["atr14"] / df["終値"]
    df["vol20_pct"] = df["終値"].pct_change().rolling(20).std()
    return df


def load_daily(sheet_name: str = "取引日日足") -> pd.DataFrame:
    df = pd.read_excel(INPUT, sheet_name=sheet_name)
    df = df.rename(columns={c: str(c).strip() for c in df.columns})
    df["日付"] = pd.to_datetime(df["日付"])
    df = df.sort_values("日付").drop_duplicates("日付").reset_index(drop=True)
    df = add_indicators(df)
    return df


def weekly_trades(
    daily: pd.DataFrame,
    start: str = "2016-06-01",
    both_touch_policy: str = "skip",
    range_daily: pd.DataFrame | None = None,
    label: str = "trade_day_range",
) -> pd.DataFrame:
    range_daily = daily if range_daily is None else range_daily
    d = daily[daily["日付"] >= pd.Timestamp(start) - pd.Timedelta(days=120)].copy()
    rd = range_daily[range_daily["日付"] >= pd.Timestamp(start) - pd.Timedelta(days=120)].copy()
    d["week_start"] = d["日付"] - pd.to_timedelta(d["日付"].dt.weekday, unit="D")
    d["dow"] = d["日付"].dt.weekday
    rd["week_start"] = rd["日付"] - pd.to_timedelta(rd["日付"].dt.weekday, unit="D")
    rd["dow"] = rd["日付"].dt.weekday
    rows = []
    for week, g in d.groupby("week_start", sort=True):
        g = g.sort_values("日付")
        rg = rd[rd["week_start"] == week].sort_values("日付")
        mt = rg[rg["dow"].isin([0, 1])]
        trade_mt = g[g["dow"].isin([0, 1])]
        rest = g[g["dow"] >= 2]
        if len(mt) < 2 or len(trade_mt) < 2 or rest.empty:
            continue
        range_high = mt["高値"].max()
        range_low = mt["安値"].min()
        range2 = range_high - range_low
        entry = None
        for _, r in rest.iterrows():
            up = r["高値"] >= range_high
            dn = r["安値"] <= range_low
            if up and dn:
                if both_touch_policy == "buy":
                    entry = {
                        "entry_date": r["日付"],
                        "direction": 1,
                        "entry_price": range_high,
                        "ambiguous": True,
                    }
                elif both_touch_policy == "sell":
                    entry = {
                        "entry_date": r["日付"],
                        "direction": -1,
                        "entry_price": range_low,
                        "ambiguous": True,
                    }
                else:
                    entry = {
                        "entry_date": r["日付"],
                        "direction": 0,
                        "entry_price": np.nan,
                        "ambiguous": True,
                    }
                break
            if up:
                entry = {
                    "entry_date": r["日付"],
                    "direction": 1,
                    "entry_price": range_high,
                    "ambiguous": False,
                }
                break
            if dn:
                entry = {
                    "entry_date": r["日付"],
                    "direction": -1,
                    "entry_price": range_low,
                    "ambiguous": False,
                }
                break
        exit_row = g.iloc[-1]
        sq = second_friday(week.year, week.month)
        is_sq_week = week <= sq <= week + pd.Timedelta(days=6)
        is_major_sq_week = is_sq_week and week.month in [3, 6, 9, 12]
        anchor = trade_mt.iloc[-1]
        base = {
            "week_start": week,
            "range_source": label,
            "exit_date": exit_row["日付"],
            "exit_price": exit_row["終値"],
            "range_high": range_high,
            "range_low": range_low,
            "range2": range2,
            "is_sq_week": is_sq_week,
            "is_major_sq_week": is_major_sq_week,
            "hodl_week_points": exit_row["終値"] - g.iloc[0]["始値"],
            "buy_week_points": exit_row["終値"] - range_high,
            "week_of_month": int((week.day - 1) // 7 + 1),
        }
        for col in INDICATORS:
            if col == "range2_atr":
                base[col] = range2 / anchor["atr14"] if anchor["atr14"] and not pd.isna(anchor["atr14"]) else np.nan
            elif col == "week_of_month":
                continue
            else:
                base[col] = anchor.get(col, np.nan)
        if entry is None or (entry["ambiguous"] and both_touch_policy == "skip"):
            rows.append(
                {
                    **base,
                    "entry_date": pd.NaT if entry is None else entry["entry_date"],
                    "direction": 0,
                    "entry_price": np.nan,
                    "points": 0.0,
                    "entered": False,
                    "ambiguous": bool(entry and entry["ambiguous"]),
                }
            )
        else:
            points = (exit_row["終値"] - entry["entry_price"]) * entry["direction"]
            rows.append(
                {
                    **base,
                    **entry,
                    "points": float(points),
                    "entered": True,
                }
            )
    out = pd.DataFrame(rows)
    out = out[out["week_start"] >= pd.Timestamp(start)].reset_index(drop=True)
    return out


def perf(points: pd.Series, entered: pd.Series | None = None) -> Perf:
    pts = points.fillna(0).astype(float)
    if entered is not None:
        exposure = float(entered.mean())
        trade_pts = pts[entered.fillna(False).astype(bool)]
    else:
        exposure = 1.0
        trade_pts = pts
    wins = trade_pts[trade_pts > 0]
    losses = trade_pts[trade_pts < 0]
    pf = float(wins.sum() / abs(losses.sum())) if abs(losses.sum()) > 0 else math.inf
    eq = pts.cumsum()
    dd = eq - eq.cummax()
    sd = pts.std(ddof=1)
    sharpe = float(pts.mean() / sd * math.sqrt(52)) if sd and not pd.isna(sd) else 0.0
    return Perf(
        n=int(len(trade_pts)),
        total_points=float(pts.sum()),
        avg_points=float(trade_pts.mean()) if len(trade_pts) else 0.0,
        win_rate=float((trade_pts > 0).mean()) if len(trade_pts) else 0.0,
        profit_factor=pf,
        max_drawdown=float(dd.min()) if len(dd) else 0.0,
        sharpe_weekly=sharpe,
        exposure=exposure,
    )


def summarize(name: str, points: pd.Series, entered: pd.Series | None = None) -> dict:
    p = perf(points, entered)
    return {"strategy": name, **p.__dict__}


def simple_filters(trades: pd.DataFrame) -> list[dict]:
    results = []
    base_mask = trades["entered"]
    filters = {
        "SQ週除外(毎月)": ~trades["is_sq_week"],
        "SQ週除外(3/6/9/12月)": ~trades["is_major_sq_week"],
        "買いのみ": trades["direction"] == 1,
        "売りのみ": trades["direction"] == -1,
        "20日MA上なら買いのみ": (trades["direction"] == 1) & (trades["close_vs_ma20"] > 0),
        "20日MA下なら売りのみ": (trades["direction"] == -1) & (trades["close_vs_ma20"] < 0),
        "4週上昇時のみ": trades["ret_4w"] > 0,
        "4週下落時のみ": trades["ret_4w"] < 0,
        "RSI 40-70": trades["rsi14"].between(40, 70),
        "低ボラ半分": trades["atr14_pct"] <= trades["atr14_pct"].median(),
        "月火レンジ/ATR 0.5-1.5": trades["range2_atr"].between(0.5, 1.5),
    }
    for name, mask in filters.items():
        m = base_mask & mask.fillna(False)
        pts = trades["points"].where(m, 0.0)
        results.append(summarize(name, pts, m))
    return results


def sq_reversal_filters(trades: pd.DataFrame) -> list[dict]:
    results = []
    cases = [
        ("毎月SQ週のみ", trades["is_sq_week"]),
        ("メジャーSQ週のみ", trades["is_major_sq_week"]),
    ]
    for label, sq_mask in cases:
        sq_mask = sq_mask.fillna(False).astype(bool)
        buy_mask = sq_mask & ((trades["direction"] == -1) | trades["ambiguous"].fillna(False).astype(bool))
        buy_points = trades["exit_price"] - trades["range_low"]
        results.append(summarize(f"{label}: 逆張り買いのみ(下ブレイク買い)", buy_points.where(buy_mask, 0.0), buy_mask))

        sell_mask = sq_mask & ((trades["direction"] == 1) | trades["ambiguous"].fillna(False).astype(bool))
        sell_points = trades["range_high"] - trades["exit_price"]
        results.append(summarize(f"{label}: 逆張り売りのみ(上ブレイク売り)", sell_points.where(sell_mask, 0.0), sell_mask))
    return results


def walk_forward_rules(trades: pd.DataFrame, long_only: bool = False) -> tuple[pd.Series, list[dict]]:
    df = trades.copy()
    base = df["entered"]
    if long_only:
        base &= df["direction"] == 1
    candidates = []
    for col in INDICATORS:
        if col == "week_of_month":
            for wom in sorted(df[col].dropna().unique()):
                candidates.append((f"week_of_month=={int(wom)}", df[col] == wom))
            continue
        s = df[col]
        qs = s.quantile([0.3, 0.5, 0.7]).dropna().unique()
        for q in qs:
            candidates.append((f"{col}>={q:.4g}", s >= q))
            candidates.append((f"{col}<={q:.4g}", s <= q))
    out = pd.Series(0.0, index=df.index)
    chosen = []
    min_train = 156
    for i in range(min_train, len(df)):
        train = df.iloc[:i]
        best = None
        for name, mask_all in candidates:
            m = (base & mask_all).iloc[:i]
            if int(m.sum()) < 25:
                continue
            score = train["points"].where(m, 0.0).mean()
            if best is None or score > best[0]:
                best = (score, name, mask_all)
        if best is not None and bool((base & best[2]).iloc[i]):
            out.iloc[i] = df["points"].iloc[i]
            chosen.append({"week_start": df["week_start"].iloc[i], "rule": best[1], "train_mean": best[0]})
    return out, chosen


def logistic_walk_forward(trades: pd.DataFrame, long_only: bool = False) -> tuple[pd.Series, pd.Series]:
    df = trades.copy()
    base = df["entered"]
    if long_only:
        base &= df["direction"] == 1
    X = df[INDICATORS].copy()
    X["direction"] = df["direction"]
    y = (df["points"] > 0).astype(int)
    out = pd.Series(0.0, index=df.index)
    probs = pd.Series(np.nan, index=df.index)
    min_train = 208
    for i in range(min_train, len(df)):
        train_mask = base.iloc[:i]
        if int(train_mask.sum()) < 60 or y.iloc[:i][train_mask].nunique() < 2:
            continue
        x_train = X.iloc[:i][train_mask].astype(float)
        y_train = y.iloc[:i][train_mask].astype(float).to_numpy()
        med = x_train.median()
        x_train = x_train.fillna(med)
        mu = x_train.mean()
        sigma = x_train.std(ddof=0).replace(0, 1.0)
        z = ((x_train - mu) / sigma).to_numpy()
        z = np.column_stack([np.ones(len(z)), z])
        weights = np.where(y_train == 1, 0.5 / max((y_train == 1).mean(), 1e-6), 0.5 / max((y_train == 0).mean(), 1e-6))
        beta = np.zeros(z.shape[1])
        lr = 0.08
        reg = 4.0
        for _ in range(450):
            pred = 1 / (1 + np.exp(-np.clip(z @ beta, -30, 30)))
            grad = (z.T @ ((pred - y_train) * weights)) / len(z)
            grad[1:] += reg * beta[1:] / len(z)
            beta -= lr * grad
        x_one = X.iloc[[i]].astype(float).fillna(med)
        z_one = np.column_stack([np.ones(len(x_one)), ((x_one - mu) / sigma).to_numpy()])
        p = float(1 / (1 + np.exp(-np.clip(z_one @ beta, -30, 30)))[0])
        probs.iloc[i] = p
        train_probs = pd.Series(1 / (1 + np.exp(-np.clip(z @ beta, -30, 30))), index=df.index[:i][train_mask])
        threshold = float(train_probs.quantile(0.6))
        if bool(base.iloc[i]) and p >= threshold:
            out.iloc[i] = df["points"].iloc[i]
    return out, probs


def lightgbm_walk_forward(trades: pd.DataFrame, long_only: bool = False) -> tuple[pd.Series, pd.Series]:
    import lightgbm as lgb

    df = trades.copy()
    base = df["entered"]
    if long_only:
        base &= df["direction"] == 1
    X = df[INDICATORS].copy()
    X["direction"] = df["direction"]
    y = (df["points"] > 0).astype(int)
    out = pd.Series(0.0, index=df.index)
    probs = pd.Series(np.nan, index=df.index)
    min_train = 208
    for i in range(min_train, len(df)):
        train_mask = base.iloc[:i]
        if int(train_mask.sum()) < 80 or y.iloc[:i][train_mask].nunique() < 2:
            continue
        x_train = X.iloc[:i][train_mask]
        y_train = y.iloc[:i][train_mask]
        params = {
            "objective": "binary",
            "metric": "binary_logloss",
            "learning_rate": 0.04,
            "num_leaves": 7,
            "max_depth": 3,
            "min_child_samples": 25,
            "bagging_fraction": 0.85,
            "bagging_freq": 1,
            "feature_fraction": 0.85,
            "lambda_l1": 0.3,
            "lambda_l2": 3.0,
            "seed": 42,
            "verbosity": -1,
            "force_col_wise": True,
        }
        dataset = lgb.Dataset(x_train, label=y_train, free_raw_data=True)
        model = lgb.train(params, dataset, num_boost_round=35)
        p = float(model.predict(X.iloc[[i]])[0])
        probs.iloc[i] = p
        train_probs = pd.Series(model.predict(x_train), index=x_train.index)
        threshold = float(train_probs.quantile(0.6))
        if bool(base.iloc[i]) and p >= threshold:
            out.iloc[i] = df["points"].iloc[i]
    return out, probs


def main() -> None:
    daily = load_daily()
    day_daily = load_daily("日中日足")
    trades = weekly_trades(daily, "2016-06-01")
    trades_buy_touch = weekly_trades(daily, "2016-06-01", both_touch_policy="buy")
    trades_day_range = weekly_trades(
        daily,
        "2016-06-01",
        range_daily=day_daily,
        label="day_session_range",
    )
    trades_day_range_buy_touch = weekly_trades(
        daily,
        "2016-06-01",
        both_touch_policy="buy",
        range_daily=day_daily,
        label="day_session_range",
    )
    trades.to_csv(OUT_DIR / "weekly_trades.csv", index=False, encoding="utf-8-sig")
    trades_buy_touch.to_csv(OUT_DIR / "weekly_trades_both_touch_buy.csv", index=False, encoding="utf-8-sig")
    trades_day_range.to_csv(OUT_DIR / "weekly_trades_day_session_range.csv", index=False, encoding="utf-8-sig")
    trades_day_range_buy_touch.to_csv(
        OUT_DIR / "weekly_trades_day_session_range_both_touch_buy.csv", index=False, encoding="utf-8-sig"
    )

    summaries = []
    base = trades["entered"] & ~trades["ambiguous"]
    base_buy_touch = trades_buy_touch["entered"]
    summaries.append(summarize("基本: 売買あり", trades["points"].where(base, 0.0), base))
    long_mask = base & (trades["direction"] == 1)
    summaries.append(summarize("基本: 買いのみ", trades["points"].where(long_mask, 0.0), long_mask))
    long_touch_mask = base_buy_touch & (trades_buy_touch["direction"] == 1)
    summaries.append(
        summarize(
            "基本: 買いのみ(上下同日タッチは買い)",
            trades_buy_touch["points"].where(long_touch_mask, 0.0),
            long_touch_mask,
        )
    )
    summaries.append(summarize("HODL相当: 週初始値→週末終値", trades["hodl_week_points"], None))
    summaries.extend(simple_filters(trades))
    summaries.extend(sq_reversal_filters(trades))

    day_base = trades_day_range["entered"] & ~trades_day_range["ambiguous"]
    day_long_touch = trades_day_range_buy_touch["entered"] & (trades_day_range_buy_touch["direction"] == 1)
    summaries.append(
        summarize(
            "日中レンジ: 基本 売買あり",
            trades_day_range["points"].where(day_base, 0.0),
            day_base,
        )
    )
    summaries.append(
        summarize(
            "日中レンジ: 買いのみ(上下同日タッチは買い)",
            trades_day_range_buy_touch["points"].where(day_long_touch, 0.0),
            day_long_touch,
        )
    )
    for sq_name, sq_mask in [
        ("毎月SQ除外", ~trades_day_range_buy_touch["is_sq_week"].fillna(False).astype(bool)),
        ("メジャーSQ除外", ~trades_day_range_buy_touch["is_major_sq_week"].fillna(False).astype(bool)),
    ]:
        m = day_long_touch & sq_mask
        summaries.append(
            summarize(
                f"日中レンジ: 買いのみ(上下同日タッチは買い)+{sq_name}",
                trades_day_range_buy_touch["points"].where(m, 0.0),
                m,
            )
        )
    for result in sq_reversal_filters(trades_day_range):
        result["strategy"] = "日中レンジ: " + result["strategy"]
        summaries.append(result)

    rule_pts, rule_chosen = walk_forward_rules(trades, long_only=False)
    summaries.append(summarize("WF単一ルール選択: 売買あり", rule_pts, rule_pts != 0))
    rule_long_pts, _ = walk_forward_rules(trades, long_only=True)
    summaries.append(summarize("WF単一ルール選択: 買いのみ", rule_long_pts, rule_long_pts != 0))
    ml_pts, probs = logistic_walk_forward(trades, long_only=False)
    summaries.append(summarize("WFロジスティックML: 売買あり", ml_pts, ml_pts != 0))
    ml_long_pts, probs_long = logistic_walk_forward(trades, long_only=True)
    summaries.append(summarize("WFロジスティックML: 買いのみ", ml_long_pts, ml_long_pts != 0))
    ml_touch_long_pts, ml_touch_long_probs = logistic_walk_forward(trades_buy_touch, long_only=True)
    summaries.append(
        summarize(
            "WFロジスティックML: 買いのみ(上下同日タッチは買い)",
            ml_touch_long_pts,
            ml_touch_long_pts != 0,
        )
    )
    lgbm_pts, lgbm_probs = lightgbm_walk_forward(trades, long_only=False)
    summaries.append(summarize("WF LightGBM: 売買あり", lgbm_pts, lgbm_pts != 0))
    lgbm_long_pts, lgbm_long_probs = lightgbm_walk_forward(trades, long_only=True)
    summaries.append(summarize("WF LightGBM: 買いのみ", lgbm_long_pts, lgbm_long_pts != 0))
    lgbm_touch_long_pts, lgbm_touch_long_probs = lightgbm_walk_forward(trades_buy_touch, long_only=True)
    summaries.append(
        summarize(
            "WF LightGBM: 買いのみ(上下同日タッチは買い)",
            lgbm_touch_long_pts,
            lgbm_touch_long_pts != 0,
        )
    )

    summary = pd.DataFrame(summaries)
    summary = summary.sort_values(["total_points", "sharpe_weekly"], ascending=False)
    summary.to_csv(OUT_DIR / "summary.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(rule_chosen).to_csv(OUT_DIR / "wf_rules_chosen.csv", index=False, encoding="utf-8-sig")
    trades.assign(
        ml_prob=probs,
        ml_long_prob=probs_long,
        lgbm_prob=lgbm_probs,
        lgbm_long_prob=lgbm_long_probs,
        lgbm_points=lgbm_pts,
        lgbm_long_points=lgbm_long_pts,
    ).to_csv(
        OUT_DIR / "weekly_trades_with_ml.csv", index=False, encoding="utf-8-sig"
    )
    trades_buy_touch.assign(
        ml_touch_long_prob=ml_touch_long_probs,
        ml_touch_long_points=ml_touch_long_pts,
        lgbm_touch_long_prob=lgbm_touch_long_probs,
        lgbm_touch_long_points=lgbm_touch_long_pts,
    ).to_csv(
        OUT_DIR / "weekly_trades_both_touch_buy_with_ml.csv", index=False, encoding="utf-8-sig"
    )
    trades_day_range.to_csv(OUT_DIR / "weekly_trades_day_session_range_with_ml.csv", index=False, encoding="utf-8-sig")
    trades_day_range_buy_touch.to_csv(
        OUT_DIR / "weekly_trades_day_session_range_both_touch_buy_with_ml.csv",
        index=False,
        encoding="utf-8-sig",
    )

    report = {
        "data": {
            "sheet": "取引日日足",
            "daily_rows": int(len(daily)),
            "daily_start": str(daily["日付"].min().date()),
            "daily_end": str(daily["日付"].max().date()),
            "test_start": str(trades["week_start"].min().date()),
            "test_end": str(trades["week_start"].max().date()),
            "weeks": int(len(trades)),
            "entered_weeks": int(base.sum()),
            "ambiguous_weeks": int(trades["ambiguous"].sum()),
            "both_touch_buy_entries": int(long_touch_mask.sum()),
            "day_session_range_entries": int(day_base.sum()),
            "day_session_range_both_touch_buy_entries": int(day_long_touch.sum()),
        },
        "assumptions": [
            "取引日日足を使用",
            "月曜・火曜の高値/安値をレンジ化",
            "水曜以降に上限/下限へ到達した価格で約定",
            "標準の売買あり集計では同じ日に上下両方へ到達した週を日足では順序不明のため見送り",
            "買いのみ(上下同日タッチは買い)集計では、同じ日に上下両方へ到達した週をレンジ上限で買い約定として扱う",
            "日中レンジ版では月曜火曜の高値安値のみ日中日足で計算し、水曜以降のブレイク判定と決済は取引日日足を使用",
            "週の最終取引日終値で決済",
            "手数料・スリッページ未控除",
            "MLはウォークフォワード、各週時点で過去データのみ学習",
            f"使用インジケータは {len(INDICATORS)} 個: {', '.join(INDICATORS)}",
        ],
    }
    (OUT_DIR / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
