# AWS Lambda deployment

This repository deploys `notify_weekly_225_strategy.py` to AWS Lambda with AWS SAM.

## Schedule

The Lambda runs on this Asia/Tokyo schedule:

- Monday-Saturday at 07:30
- Monday-Friday at 15:40

Edit `template.yaml` if you want a different schedule:

```yaml
MorningSchedule:
  Type: ScheduleV2
  Properties:
    ScheduleExpression: cron(30 7 ? * MON-SAT *)
    ScheduleExpressionTimezone: Asia/Tokyo

AfternoonSchedule:
  Type: ScheduleV2
  Properties:
    ScheduleExpression: cron(40 15 ? * MON-FRI *)
    ScheduleExpressionTimezone: Asia/Tokyo
```

## GitHub repository settings

Create these GitHub Actions secrets:

- `AWS_ROLE_TO_ASSUME`: IAM role ARN for GitHub Actions OIDC deployment.
- `TELEGRAM_BOT_TOKEN`: optional Telegram bot token.
- `TELEGRAM_CHAT_ID`: optional Telegram chat ID.
- `DISCORD_WEBHOOK_URL`: optional Discord webhook URL.

Create these GitHub Actions variables if you need non-default values:

- `AWS_REGION`: defaults to `ap-northeast-1`.
- `NAVI225_URL`: defaults to `https://225navi.com/data/data3/`.

## AWS prerequisites

Create a GitHub OIDC IAM role that can deploy this SAM stack. The role needs
permissions for CloudFormation, Lambda, IAM role creation, EventBridge Scheduler,
S3 deployment artifacts, and CloudWatch Logs.

Restrict the trust policy to this repository:

```json
{
  "Effect": "Allow",
  "Principal": {
    "Federated": "arn:aws:iam::<AWS_ACCOUNT_ID>:oidc-provider/token.actions.githubusercontent.com"
  },
  "Action": "sts:AssumeRoleWithWebIdentity",
  "Condition": {
    "StringEquals": {
      "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
    },
    "StringLike": {
      "token.actions.githubusercontent.com:sub": "repo:selimsivad49/225break:*"
    }
  }
}
```

## Local test

```powershell
python notify_weekly_225_strategy.py --date 2026-06-10 --dry-run
```

## Manual Lambda test event

```json
{
  "date": "2026-06-10",
  "dry_run": true
}
```
