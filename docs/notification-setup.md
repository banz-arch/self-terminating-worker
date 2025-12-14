# 通知設定ガイド

翻訳完了時に Discord または Slack に通知を送信する設定手順です。

---

## 環境設定ファイル

Worker の環境変数は `systemd/worker.env` で管理します（git管理外）。

**初回セットアップ:**

```bash
# テンプレートからコピー
cp systemd/worker.env.template systemd/worker.env

# SQS_QUEUE_URL を設定（CDK 出力から取得）
vi systemd/worker.env
```

**EC2へのデプロイ:**

```bash
# scp でプロジェクト全体を /opt/stw に直接転送
scp -r -i ~/.ssh/stw-ec2-key.pem . ec2-user@<ELASTIC_IP>:/opt/stw/
```

---

## Discord 通知（推奨）

### 1. Discord Webhook URL の取得

1. Discord サーバーの **サーバー設定** を開く
2. **連携サービス** → **ウェブフック** を選択
3. **新しいウェブフック** をクリック
4. 通知先チャンネルを選択
5. **ウェブフックURLをコピー** をクリック

URL 形式: `https://discord.com/api/webhooks/XXXX/YYYY`

### 2. AWS Secrets Manager にシークレット作成

```bash
aws secretsmanager create-secret \
  --name "self-terminating-worker/discord-webhook" \
  --description "Discord webhook URL for translation worker notifications" \
  --secret-string '{"webhook_url":"YOUR_DISCORD_WEBHOOK_URL"}' \
  --profile stw-demo
```

### 3. ローカルの worker.env を更新

```bash
vi systemd/worker.env
```

以下の行を追加（コメントアウトを解除）:

```ini
DISCORD_SECRET_NAME=self-terminating-worker/discord-webhook
```

### 4. EC2 にデプロイ

```bash
# プロジェクトを /opt/stw に直接 scp
scp -r -i ~/.ssh/stw-ec2-key.pem . ec2-user@<ELASTIC_IP>:/opt/stw/

# SSH 接続してデプロイスクリプト実行
ssh -i ~/.ssh/stw-ec2-key.pem ec2-user@<ELASTIC_IP>
/opt/stw/scripts/04-deploy-worker.sh
sudo systemctl restart translation-worker
```

### 5. 動作確認

ログで Discord 通知の状態を確認:

```bash
sudo journalctl -u translation-worker -f
```

成功時のログ:
```
Discord webhook URL retrieved from Secrets Manager
...
Discord notification sent
```

---

## Slack 通知（TODO: 未テスト）

> **注意**: Slack 通知は実装済みですが、テストされていません。
> Discord を推奨します。

### 1. Slack App の作成

1. [Slack API](https://api.slack.com/apps) にアクセス
2. **Create New App** → **From scratch**
3. **Incoming Webhooks** を有効化
4. **Add New Webhook to Workspace** でチャンネルを選択
5. Webhook URL をコピー

URL 形式: `https://hooks.slack.com/services/TXXXXX/BXXXXX/XXXXXX`

### 2. AWS Secrets Manager にシークレット作成

```bash
aws secretsmanager create-secret \
  --name "self-terminating-worker/slack-webhook" \
  --description "Slack webhook URL for translation worker notifications" \
  --secret-string '{"webhook_url":"YOUR_SLACK_WEBHOOK_URL"}' \
  --profile stw-demo
```

### 3. worker.env を更新

```bash
vi systemd/worker.env
```

以下の行を追加:

```ini
SLACK_SECRET_NAME=self-terminating-worker/slack-webhook
```

---

## トラブルシューティング

### シークレット取得エラー

```
Failed to get Discord webhook URL: An error occurred (AccessDeniedException)
```

**原因**: IAM ポリシーに Secrets Manager 読み取り権限がない

**解決**: CDK の `controller_stack.py` で `SecretsManagerRead` ポリシーが正しく設定されているか確認

### Webhook 送信エラー

```
Failed to send Discord notification: 400 Bad Request
```

**原因**: Webhook URL が無効または削除された

**解決**: Discord でウェブフックを再作成し、Secrets Manager を更新

```bash
aws secretsmanager update-secret \
  --secret-id "self-terminating-worker/discord-webhook" \
  --secret-string '{"webhook_url":"NEW_WEBHOOK_URL"}' \
  --profile stw-demo
```

---

## 環境変数一覧

設定ファイル: `systemd/worker.env` (ローカル) → `/opt/stw/systemd/worker.env` (EC2)

| 変数名 | 必須 | 説明 | 例 |
|--------|------|------|-----|
| `SQS_QUEUE_URL` | Yes | SQS キュー URL | `https://sqs.us-east-1.amazonaws.com/...` |
| `AWS_REGION` | No | AWS リージョン（デフォルト: us-east-1） | `us-east-1` |
| `VLLM_MODEL` | No | vLLM モデル名 | `mistralai/Ministral-3-8B-Instruct-2512` |
| `IDLE_TIMEOUT_SECONDS` | No | アイドルタイムアウト（秒） | `600` |
| `DISCORD_SECRET_NAME` | No | Discord webhook シークレット名 | `self-terminating-worker/discord-webhook` |
| `SLACK_SECRET_NAME` | No | Slack webhook シークレット名（TODO） | `self-terminating-worker/slack-webhook` |
| `DUMMY_MODE` | No | テストモード（vLLM スキップ） | `true` |

**通知優先順位**: Discord が設定されている場合、Slack は無視されます。
