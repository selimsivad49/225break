# 225break

日経225mini の週次レンジ通知スクリプトです。

ローカル実行:

```powershell
python notify_weekly_225_strategy.py --dry-run
```

AWS Lambda への定期デプロイは AWS SAM と GitHub Actions で管理します。
設定手順は [DEPLOYMENT.md](DEPLOYMENT.md) を参照してください。
