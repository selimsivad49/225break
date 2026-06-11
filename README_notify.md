# 日経225mini 週次レンジ通知

`notify_weekly_225_strategy.py` は 225navi の日足データから当週の月曜・火曜の日中レンジを取得し、その週の推奨エントリー手法を Telegram / Discord に通知します。

## ルール

- レンジ: 月曜・火曜の「日中」高値安値
- エントリー判定: 水曜以降。ナイトセッション中のブレイクも対象
- 手じまい: 週最終取引日の日中終値
- 非SQ週: 日中月火レンジ上限を上ブレイクしたら買い
- 通常SQ週: 日中月火レンジ下限を下ブレイクしたら逆張り買い
- メジャーSQ週: 日中月火レンジ上限を上ブレイクしたら逆張り売り

## 設定

`.env.example` を参考に `.env` を作成します。

Telegram は `TELEGRAM_BOT_TOKEN` と `TELEGRAM_CHAT_ID` の両方が設定されている場合だけ送信します。

Discord は `DISCORD_WEBHOOK_URL` が設定されている場合だけ送信します。

どちらも未設定の場合、通知は送らず、メッセージだけ標準出力に表示します。

## 実行

```powershell
& 'C:\Users\agehama\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' notify_weekly_225_strategy.py
```

dry-run:

```powershell
& 'C:\Users\agehama\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' notify_weekly_225_strategy.py --dry-run
```

日付指定:

```powershell
& 'C:\Users\agehama\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' notify_weekly_225_strategy.py --date 2026-05-26 --dry-run
```
