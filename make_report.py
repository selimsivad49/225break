from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter


OUT = Path("outputs")


def fmt_float(x):
    if pd.isna(x):
        return ""
    return float(x)


def main() -> None:
    summary = pd.read_csv(OUT / "summary.csv")
    trades = pd.read_csv(OUT / "weekly_trades_with_ml.csv", parse_dates=["week_start", "entry_date", "exit_date"])
    base_trades = pd.read_csv(OUT / "weekly_trades.csv", parse_dates=["week_start", "entry_date", "exit_date"])
    trades_touch = pd.read_csv(
        OUT / "weekly_trades_both_touch_buy_with_ml.csv",
        parse_dates=["week_start", "entry_date", "exit_date"],
    )
    day_range_trades = pd.read_csv(
        OUT / "weekly_trades_day_session_range.csv",
        parse_dates=["week_start", "entry_date", "exit_date"],
    )
    day_range_touch = pd.read_csv(
        OUT / "weekly_trades_day_session_range_both_touch_buy_with_ml.csv",
        parse_dates=["week_start", "entry_date", "exit_date"],
    )
    curves = pd.DataFrame(
        {
            "week_start": trades["week_start"],
            "基本_売買あり": trades["points"].where(trades["entered"] & ~trades["ambiguous"], 0).cumsum(),
            "基本_買いのみ": trades["points"].where(
                trades["entered"] & ~trades["ambiguous"] & (trades["direction"] == 1), 0
            ).cumsum(),
            "基本_買いのみ_上下同日タッチ買い": trades_touch["points"].where(
                trades_touch["entered"] & (trades_touch["direction"] == 1), 0
            ).cumsum(),
            "SQ週除外_毎月": trades["points"].where(
                trades["entered"] & ~trades["ambiguous"] & ~trades["is_sq_week"], 0
            ).cumsum(),
            "LightGBM_売買あり": trades["lgbm_points"].fillna(0).cumsum(),
            "LightGBM_買いのみ": trades["lgbm_long_points"].fillna(0).cumsum(),
            "LightGBM_買いのみ_上下同日タッチ買い": trades_touch["lgbm_touch_long_points"].fillna(0).cumsum(),
            "HODL相当": trades["hodl_week_points"].cumsum(),
        }
    )
    diag_frames = []
    diag_return_frames = []
    diag_specs = [
        (
            "毎月SQ・逆張り買い",
            base_trades,
            base_trades["is_sq_week"].astype(bool)
            & ((base_trades["direction"] == -1) | base_trades["ambiguous"].astype(bool)),
            base_trades["exit_price"] - base_trades["range_low"],
        ),
        (
            "メジャーSQ・逆張り売り",
            base_trades,
            base_trades["is_major_sq_week"].astype(bool)
            & ((base_trades["direction"] == 1) | base_trades["ambiguous"].astype(bool)),
            base_trades["range_high"] - base_trades["exit_price"],
        ),
        (
            "日中レンジ・毎月SQ・逆張り買い",
            day_range_trades,
            day_range_trades["is_sq_week"].astype(bool)
            & ((day_range_trades["direction"] == -1) | day_range_trades["ambiguous"].astype(bool)),
            day_range_trades["exit_price"] - day_range_trades["range_low"],
        ),
        (
            "日中レンジ・メジャーSQ・逆張り売り",
            day_range_trades,
            day_range_trades["is_major_sq_week"].astype(bool)
            & ((day_range_trades["direction"] == 1) | day_range_trades["ambiguous"].astype(bool)),
            day_range_trades["range_high"] - day_range_trades["exit_price"],
        ),
    ]
    for strategy_name, source_df, mask, points in diag_specs:
        t = source_df.loc[mask].copy()
        t["strategy"] = strategy_name
        t["points"] = points.loc[mask].astype(float)
        if "買い" in strategy_name:
            t["return"] = t["points"] / t["range_low"]
        else:
            t["return"] = t["points"] / t["range_high"]
        t["year"] = t["week_start"].dt.year
        diag_frames.append(t)
        diag_return_frames.append(t)
    sq_diag = pd.concat(diag_frames, ignore_index=True)
    annual = (
        sq_diag.groupby(["strategy", "year"])["points"]
        .agg(n="count", total="sum", avg="mean", wins=lambda s: (s > 0).sum(), win_rate=lambda s: (s > 0).mean(), worst="min", best="max")
        .reset_index()
    )
    sq_return_diag = pd.concat(diag_return_frames, ignore_index=True)
    annual_return = (
        sq_return_diag.groupby(["strategy", "year"])["return"]
        .agg(
            n="count",
            total_return="sum",
            compound_return=lambda s: (1 + s).prod() - 1,
            avg_return="mean",
            wins=lambda s: (s > 0).sum(),
            win_rate=lambda s: (s > 0).mean(),
            worst_return="min",
            best_return="max",
        )
        .reset_index()
    )
    worst = sq_diag.sort_values(["strategy", "points"]).groupby("strategy").head(10)
    worst_return = sq_return_diag.sort_values(["strategy", "return"]).groupby("strategy").head(10)

    out_path = OUT / "225break_backtest_report.xlsx"
    try:
        out_path.open("ab").close()
    except PermissionError:
        out_path = OUT / "225break_backtest_report_sqdiag.xlsx"
    with pd.ExcelWriter(out_path, engine="openpyxl", datetime_format="yyyy-mm-dd") as writer:
        summary.to_excel(writer, sheet_name="Summary", index=False)
        curves.to_excel(writer, sheet_name="Equity", index=False)
        trades.to_excel(writer, sheet_name="WeeklyTrades", index=False)
        trades_touch.to_excel(writer, sheet_name="TouchBuyTrades", index=False)
        day_range_trades.to_excel(writer, sheet_name="DayRangeTrades", index=False)
        day_range_touch.to_excel(writer, sheet_name="DayRangeTouchBuy", index=False)
        annual.to_excel(writer, sheet_name="SQReversalAnnual", index=False)
        worst.to_excel(writer, sheet_name="SQReversalWorst", index=False)
        annual_return.to_excel(writer, sheet_name="SQReversalAnnualPct", index=False)
        worst_return.to_excel(writer, sheet_name="SQReversalWorstPct", index=False)

    out_path = out_path.resolve()
    wb = load_workbook(out_path)
    header_fill = PatternFill("solid", fgColor="D9EAF7")
    thin = Side(style="thin", color="B7C9D6")
    border = Border(bottom=thin)
    for sheet_name in [
        "Summary",
        "Equity",
        "WeeklyTrades",
        "TouchBuyTrades",
        "DayRangeTrades",
        "DayRangeTouchBuy",
        "SQReversalAnnual",
        "SQReversalWorst",
        "SQReversalAnnualPct",
        "SQReversalWorstPct",
    ]:
        ws = wb[sheet_name]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill
            cell.border = border
        for col_idx, col_cells in enumerate(ws.columns, 1):
            header = ws.cell(1, col_idx).value
            width = min(max(len(str(header)) + 2, 12), 28)
            if header == "strategy":
                width = 30
            ws.column_dimensions[get_column_letter(col_idx)].width = width
            if "date" in str(header).lower() or header == "week_start":
                for cell in col_cells[1:]:
                    cell.number_format = "yyyy-mm-dd"
            elif header in ["win_rate", "exposure"] or "return" in str(header):
                for cell in col_cells[1:]:
                    cell.number_format = "0.0%"
            elif header not in ["strategy", "entry_date", "exit_date"]:
                for cell in col_cells[1:]:
                    cell.number_format = "#,##0.0"

    ws = wb["Equity"]
    chart = LineChart()
    chart.title = "Cumulative Points"
    chart.y_axis.title = "Points"
    chart.x_axis.title = "Week"
    data = Reference(ws, min_col=2, max_col=len(curves.columns), min_row=1, max_row=len(curves) + 1)
    cats = Reference(ws, min_col=1, min_row=2, max_row=len(curves) + 1)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.height = 12
    chart.width = 24
    ws.add_chart(chart, "G2")
    wb.save(str(out_path))

    print(out_path.resolve())


if __name__ == "__main__":
    main()
