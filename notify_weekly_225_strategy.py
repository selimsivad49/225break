from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path


DEFAULT_URL = "https://225navi.com/data/data3/"
JST = dt.timezone(dt.timedelta(hours=9))


@dataclass(frozen=True)
class DailyBar:
    date: dt.date
    day_open: int | None
    day_high: int | None
    day_low: int | None
    day_close: int | None
    night_open: int | None
    night_high: int | None
    night_low: int | None
    night_close: int | None


@dataclass(frozen=True)
class WeeklySignal:
    run_date: dt.date
    week_start: dt.date
    monday: DailyBar
    tuesday: DailyBar
    range_high: int
    range_low: int
    range_width: int
    is_sq_week: bool
    is_major_sq_week: bool
    strategy_name: str
    entry_rule: str
    close_rule: str
    source_url: str
    bars: tuple[DailyBar, ...]


class TableTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_table = False
        self.in_cell = False
        self.current_cell: list[str] = []
        self.current_row: list[str] = []
        self.tables: list[list[list[str]]] = []
        self.current_table: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "table":
            self.in_table = True
            self.current_table = []
        elif self.in_table and tag == "tr":
            self.current_row = []
        elif self.in_table and tag in {"td", "th"}:
            self.in_cell = True
            self.current_cell = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.in_table and tag in {"td", "th"}:
            text = re.sub(r"\s+", " ", "".join(self.current_cell)).strip()
            self.current_row.append(text)
            self.in_cell = False
        elif self.in_table and tag == "tr":
            if self.current_row:
                self.current_table.append(self.current_row)
            self.current_row = []
        elif tag == "table" and self.in_table:
            self.tables.append(self.current_table)
            self.current_table = []
            self.in_table = False

    def handle_data(self, data: str) -> None:
        if self.in_cell:
            self.current_cell.append(data)


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def fetch_html(url: str, timeout: int = 20) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 weekly-225-strategy/1.0",
            "Accept-Language": "ja,en;q=0.8",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def parse_int(value: str) -> int | None:
    value = value.strip().replace(",", "")
    if value in {"", "-"}:
        return None
    return int(value)


def parse_bars(html: str) -> list[DailyBar]:
    parser = TableTextParser()
    parser.feed(html)
    bars: list[DailyBar] = []
    for table in parser.tables:
        for row in table:
            if len(row) < 9 or not re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", row[0]):
                continue
            values = [parse_int(v) for v in row[1:9]]
            bars.append(
                DailyBar(
                    date=dt.datetime.strptime(row[0], "%Y/%m/%d").date(),
                    day_open=values[0],
                    day_high=values[1],
                    day_low=values[2],
                    day_close=values[3],
                    night_open=values[4],
                    night_high=values[5],
                    night_low=values[6],
                    night_close=values[7],
                )
            )
    if not bars:
        raise ValueError("225navi page did not contain parsable daily OHLC rows")
    return sorted({bar.date: bar for bar in bars}.values(), key=lambda b: b.date)


def week_start(date_: dt.date) -> dt.date:
    return date_ - dt.timedelta(days=date_.weekday())


def second_friday(year: int, month: int) -> dt.date:
    first = dt.date(year, month, 1)
    days_to_friday = (4 - first.weekday()) % 7
    return first + dt.timedelta(days=days_to_friday + 7)


def select_monday_tuesday(bars: list[DailyBar], target_week: dt.date) -> tuple[DailyBar, DailyBar]:
    by_date = {bar.date: bar for bar in bars}
    monday = by_date.get(target_week)
    tuesday = by_date.get(target_week + dt.timedelta(days=1))
    if monday is None or tuesday is None:
        available = ", ".join(str(b.date) for b in bars[-10:])
        raise ValueError(
            f"Monday/Tuesday day-session bars are incomplete for week {target_week}. "
            f"Recent available dates: {available}"
        )
    for label, bar in [("Monday", monday), ("Tuesday", tuesday)]:
        if bar.day_high is None or bar.day_low is None:
            raise ValueError(f"{label} day-session high/low is missing for {bar.date}")
    return monday, tuesday


def build_signal(bars: list[DailyBar], run_date: dt.date, source_url: str) -> WeeklySignal:
    target_week = week_start(run_date)
    monday, tuesday = select_monday_tuesday(bars, target_week)
    range_high = max(monday.day_high or 0, tuesday.day_high or 0)
    range_low = min(monday.day_low or 10**9, tuesday.day_low or 10**9)
    sq_date = second_friday(target_week.year, target_week.month)
    is_sq_week = target_week <= sq_date <= target_week + dt.timedelta(days=6)
    is_major_sq_week = is_sq_week and target_week.month in {3, 6, 9, 12}

    if is_major_sq_week:
        strategy_name = "メジャーSQ週: 逆張り売り"
        entry_rule = f"日中月火レンジ上限 {range_high:,} を上ブレイクしたら売り"
    elif is_sq_week:
        strategy_name = "毎月SQ週: 逆張り買い"
        entry_rule = f"日中月火レンジ下限 {range_low:,} を下ブレイクしたら買い"
    else:
        strategy_name = "非SQ週: 上ブレイク買い"
        entry_rule = f"日中月火レンジ上限 {range_high:,} を上ブレイクしたら買い"

    return WeeklySignal(
        run_date=run_date,
        week_start=target_week,
        monday=monday,
        tuesday=tuesday,
        range_high=range_high,
        range_low=range_low,
        range_width=range_high - range_low,
        is_sq_week=is_sq_week,
        is_major_sq_week=is_major_sq_week,
        strategy_name=strategy_name,
        entry_rule=entry_rule,
        close_rule="週最終取引日の日中終値で手じまい",
        source_url=source_url,
        bars=tuple(bar for bar in bars if target_week <= bar.date <= target_week + dt.timedelta(days=6)),
    )


def fmt_ohlc_value(
    value: int | None,
    *,
    mark_upper: bool = False,
    mark_lower: bool = False,
    mark_trigger: bool = False,
) -> str:
    if value is None:
        return "-"
    suffix = ""
    if mark_upper:
        suffix += "▲"
    if mark_lower:
        suffix += "▼"
    if mark_trigger:
        suffix += "★"
    return f"{value}{suffix}"


def session_line(
    bar: DailyBar,
    session_name: str,
    ohlc: tuple[int | None, int | None, int | None, int | None],
    signal: WeeklySignal,
    *,
    is_range_session: bool,
    is_trigger_session: bool,
) -> str:
    open_, high, low, close = ohlc
    upper_trigger = "上ブレイク" in signal.entry_rule and high is not None and high >= signal.range_high
    lower_trigger = "下ブレイク" in signal.entry_rule and low is not None and low <= signal.range_low
    high_text = fmt_ohlc_value(
        high,
        mark_upper=is_range_session and high == signal.range_high,
        mark_trigger=is_trigger_session and upper_trigger,
    )
    low_text = fmt_ohlc_value(
        low,
        mark_lower=is_range_session and low == signal.range_low,
        mark_trigger=is_trigger_session and lower_trigger,
    )
    return (
        f"{weekday_label(bar.date)}: {bar.date.isoformat()} {session_name} "
        f"{fmt_ohlc_value(open_)}/{high_text}/{low_text}/{fmt_ohlc_value(close)}"
    )


def weekday_label(date_: dt.date) -> str:
    return ["月", "火", "水", "木", "金", "土", "日"][date_.weekday()]


def time_series_lines(signal: WeeklySignal) -> list[str]:
    lines: list[str] = []
    trigger_start = signal.week_start + dt.timedelta(days=1)
    for bar in signal.bars:
        is_monday_or_tuesday = bar.date in {signal.week_start, signal.week_start + dt.timedelta(days=1)}
        if bar.day_open is not None:
            lines.append(
                session_line(
                    bar,
                    "日中",
                    (bar.day_open, bar.day_high, bar.day_low, bar.day_close),
                    signal,
                    is_range_session=is_monday_or_tuesday,
                    is_trigger_session=bar.date >= signal.week_start + dt.timedelta(days=2),
                )
            )
        if bar.night_open is not None:
            # 225navi labels Tuesday's night session under Tuesday's row. Treat it
            # as post-range data because the Monday-Tuesday day range is fixed.
            lines.append(
                session_line(
                    bar,
                    "夜間",
                    (bar.night_open, bar.night_high, bar.night_low, bar.night_close),
                    signal,
                    is_range_session=False,
                    is_trigger_session=bar.date >= trigger_start,
                )
            )
    return lines


def format_signal(signal: WeeklySignal) -> str:
    sq_label = "メジャーSQ週" if signal.is_major_sq_week else "SQ週" if signal.is_sq_week else "非SQ週"
    return "\n".join(
        [
            "日経225mini 週次レンジ通知",
            f"実行日: {signal.run_date.isoformat()}",
            f"対象週: {signal.week_start.isoformat()} 週 ({sq_label})",
            "",
            f"月火日中レンジ: {signal.range_high} - {signal.range_low} (幅: {signal.range_width})",
            *time_series_lines(signal),
            "",
            f"推奨手法: {signal.strategy_name}",
            f"エントリー: {signal.entry_rule}",
            f"手じまい: {signal.close_rule}",
            "",
            f"データ元: {signal.source_url}",
        ]
    )


def notify_telegram(message: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": message}).encode("utf-8")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    with urllib.request.urlopen(url, data=data, timeout=20) as response:
        response.read()
    return True


def notify_discord(message: str) -> bool:
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        return False
    payload = json.dumps({"content": message}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "weekly-225-strategy/1.0"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        response.read()
    return True


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Notify weekly Nikkei 225 mini range strategy.")
    parser.add_argument("--date", help="Run date in YYYY-MM-DD. Defaults to today.")
    parser.add_argument("--url", default=os.environ.get("NAVI225_URL", DEFAULT_URL))
    parser.add_argument("--env", default=".env", help="Path to .env file.")
    parser.add_argument("--dry-run", action="store_true", help="Print message without sending notifications.")
    return parser.parse_args()


def run_notification(*, run_date: dt.date | None = None, source_url: str | None = None, dry_run: bool = False) -> dict:
    source_url = source_url or os.environ.get("NAVI225_URL", DEFAULT_URL)
    run_date = run_date or dt.datetime.now(JST).date()

    html = fetch_html(source_url)
    signal = build_signal(parse_bars(html), run_date, source_url)
    message = format_signal(signal)

    print(message)
    if dry_run:
        print("\nDRY_RUN: notification skipped")
        return {"run_date": run_date.isoformat(), "sent": [], "message": message, "dry_run": True}

    sent = []
    if notify_telegram(message):
        sent.append("telegram")
    if notify_discord(message):
        sent.append("discord")
    if sent:
        print(f"\nSent: {', '.join(sent)}")
    else:
        print("\nNo notification destination configured. Set TELEGRAM_* or DISCORD_WEBHOOK_URL in .env.")
    return {"run_date": run_date.isoformat(), "sent": sent, "message": message, "dry_run": False}


def lambda_handler(event: dict | None, context: object) -> dict:
    event = event or {}
    run_date = dt.date.fromisoformat(event["date"]) if event.get("date") else None
    source_url = event.get("url")
    dry_run = bool(event.get("dry_run", False))
    return run_notification(run_date=run_date, source_url=source_url, dry_run=dry_run)


def main() -> int:
    args = parse_args()
    load_dotenv(Path(args.env))
    run_date = dt.date.fromisoformat(args.date) if args.date else None
    run_notification(run_date=run_date, source_url=args.url, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
