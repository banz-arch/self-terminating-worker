# Self-Terminating Translation Worker - 技術仕様書

## 1. 概要

本ドキュメントは、Self-Terminating Translation Workerの技術仕様を定義する。

### 1.1 目的

- vLLMを使用した日本語→英語翻訳をEC2上で実行
- アイドルタイムアウト後に自己停止してコストを最適化
- SQSベースのPull型アーキテクチャで動的IP管理を回避

### 1.2 スコープ

- PoC（Proof of Concept）として単一EC2インスタンスで動作
- スケールアウトは今回スコープ外
- GPUインスタンス前提（RHEL 9、NVIDIA GPU）
- ダミーモード（`DUMMY_MODE=true`）でローカルテスト可能

---

## 2. アーキテクチャ

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    SELF-TERMINATING WORKER ARCHITECTURE                      │
└─────────────────────────────────────────────────────────────────────────────┘

   ┌──────────┐         ┌──────────────┐         ┌─────────────────────────────┐
   │  Client  │         │   S3 Input   │         │      EC2 GPU Worker         │
   │  (n8n)   │         │    Bucket    │         │                             │
   └────┬─────┘         └──────┬───────┘         │  ┌─────────────────────┐   │
        │                      │                 │  │   vLLM (systemd)    │   │
        │  1. Upload file      │                 │  │   localhost:8000    │   │
        │─────────────────────>│                 │  └──────────┬──────────┘   │
        │                      │                 │             │              │
        │  2. Send SQS msg     │                 │  ┌──────────┴──────────┐   │
        │──────────────────────┼─────┐           │  │   worker.py         │   │
        │                      │     │           │  │   (systemd)         │   │
   ┌────┴─────┐                │     │           │  │                     │   │
   │   SQS    │<───────────────┼─────┘           │  │  3. Poll SQS        │   │
   │  Queue   │                │                 │  │  4. Download S3     │   │
   │          │────────────────┼─────────────────┼──│  5. Call vLLM       │   │
   └──────────┘                │                 │  │  6. Upload S3       │   │
                               │                 │  │  7. Notify Slack    │   │
   ┌──────────────┐            │                 │  │  8. Self-stop       │   │
   │  S3 Output   │<───────────┼─────────────────┼──│                     │   │
   │    Bucket    │            │                 │  └─────────────────────┘   │
   └──────────────┘            │                 └─────────────────────────────┘
                               │                              │
   ┌──────────────┐            │                              │
   │    Slack     │<───────────┼──────────────────────────────┘
   │   Webhook    │            │
   └──────────────┘            │
                               │
   ┌──────────────┐            │
   │   Secrets    │────────────┘ (Slack URL取得)
   │   Manager    │
   └──────────────┘
```

---

## 3. コンポーネント仕様

### 3.1 worker.py

メインワーカースクリプト。以下の機能を提供する。

#### 関数一覧

| 関数名 | 説明 |
|--------|------|
| `get_config()` | 環境変数から設定を読み込む |
| `get_instance_id()` | IMDSv2からEC2インスタンスIDを取得 |
| `get_slack_webhook_url()` | Secrets ManagerからSlack Webhook URLを取得 |
| `wait_for_vllm()` | vLLMの起動を待機（指数バックオフ） |
| `download_from_s3()` | S3からテキストファイルをダウンロード |
| `upload_to_s3()` | S3にテキストファイルをアップロード |
| `translate_text()` | vLLM APIで翻訳を実行 |
| `send_slack_notification()` | Slackに完了通知を送信 |
| `process_message()` | SQSメッセージを処理 |
| `stop_instance()` | EC2インスタンスを停止 |
| `main()` | メインループ |

### 3.2 translation-worker.service

systemdユニットファイル。以下の特徴を持つ。

- `After=vllm.service`: vLLMサービス起動後に開始
- `Restart=on-failure`: 異常終了時のみ再起動
- `StandardOutput=journal`: journaldへログ出力
- `User=ec2-user`: RHEL 9標準ユーザー
- `WorkingDirectory=/home/ec2-user/stw`: ワーカーディレクトリ

---

## 4. インターフェース仕様

### 4.1 SQSメッセージフォーマット

```json
{
  "input_bucket": "translation-input-bucket",
  "input_key": "uploads/2025/01/15/document.txt",
  "output_bucket": "translation-output-bucket",
  "output_key": "translations/2025/01/15/document.txt"
}
```

| フィールド | 型 | 必須 | 説明 |
|------------|------|------|------|
| `input_bucket` | string | Yes | 入力S3バケット名 |
| `input_key` | string | Yes | 入力S3オブジェクトキー |
| `output_bucket` | string | Yes | 出力S3バケット名 |
| `output_key` | string | Yes | 出力S3オブジェクトキー |

### 4.2 vLLM APIリクエスト

エンドポイント: `POST http://localhost:8000/v1/chat/completions`

```json
{
  "model": "qwen",
  "messages": [
    {
      "role": "system",
      "content": "You are a professional translator. Translate the following Japanese text into natural English. Output only the translation without any explanation."
    },
    {
      "role": "user",
      "content": "<日本語テキスト>"
    }
  ],
  "temperature": 0.3
}
```

### 4.3 Slack通知フォーマット

```json
{
  "text": "Translation completed",
  "blocks": [
    {
      "type": "section",
      "text": {
        "type": "mrkdwn",
        "text": ":white_check_mark: *Translation Completed*\n\n*Input:* `s3://bucket/path/file.txt`\n*Output:* `s3://bucket/path/file.txt`"
      }
    }
  ]
}
```

---

## 5. 設定仕様

### 5.1 環境変数

| 変数名 | 必須 | デフォルト | 説明 |
|--------|------|------------|------|
| `SQS_QUEUE_URL` | Yes | - | SQSキューURL |
| `AWS_REGION` | No | `us-east-1` | AWSリージョン |
| `VLLM_MODEL` | No | `qwen` | vLLMモデル名 |
| `IDLE_TIMEOUT_SECONDS` | No | `600` | アイドルタイムアウト秒数 |
| `SLACK_SECRET_NAME` | No | - | Secrets Managerのシークレット名（省略時は通知なし） |
| `VLLM_STARTUP_TIMEOUT` | No | `600` | vLLM起動待機最大秒数 |
| `DUMMY_MODE` | No | `false` | ダミーモード（GPU不要、ローカルテスト用） |

### 5.2 Secrets Manager

シークレット名: `translation-worker/slack-webhook`

```json
{
  "webhook_url": "<YOUR_SLACK_WEBHOOK_URL>"
}
```

---

## 6. IAM権限

### 6.1 必要な権限

| アクション | リソース | 用途 |
|------------|----------|------|
| `sqs:ReceiveMessage` | translation-queue | メッセージ受信 |
| `sqs:DeleteMessage` | translation-queue | メッセージ削除 |
| `sqs:GetQueueAttributes` | translation-queue | キュー属性取得 |
| `s3:GetObject` | 入力バケット/* | ファイル読み込み |
| `s3:PutObject` | 出力バケット/* | ファイル書き込み |
| `secretsmanager:GetSecretValue` | slack-webhook | Webhook URL取得 |
| `ec2:StopInstances` | 自インスタンス | 自己停止 |

### 6.2 EC2停止の条件

EC2のResourceTagで制限:
```json
{
  "Condition": {
    "StringEquals": {
      "ec2:ResourceTag/Name": "translation-worker"
    }
  }
}
```

---

## 7. エラーハンドリング

### 7.1 エラー種別と対応

| エラー種別 | 対応 | SQSメッセージ |
|------------|------|---------------|
| S3ダウンロード失敗 | ログ出力、削除しない | 可視性タイムアウト後に再処理 |
| vLLM翻訳失敗 | ログ出力、削除しない | 可視性タイムアウト後に再処理 |
| S3アップロード失敗 | ログ出力、削除しない | 可視性タイムアウト後に再処理 |
| Slack通知失敗 | 警告ログ、続行 | 削除（翻訳は成功） |
| 不正なメッセージ形式 | エラーログ、削除 | 削除（リトライしても無駄） |

### 7.2 vLLM起動待機

- 初期待機: 5秒
- 最大待機間隔: 30秒
- 指数バックオフ: 1.5倍
- タイムアウト: 600秒（設定可能）

---

## 8. 運用

### 8.1 ログ確認

```bash
# リアルタイムログ
journalctl -u translation-worker -f

# 過去ログ
journalctl -u translation-worker --since "1 hour ago"
```

### 8.2 サービス操作

```bash
# 起動
sudo systemctl start translation-worker

# 停止
sudo systemctl stop translation-worker

# 状態確認
sudo systemctl status translation-worker

# 再起動
sudo systemctl restart translation-worker
```

### 8.3 設定変更

```bash
# systemd設定の上書き
sudo systemctl edit translation-worker

# 例: SQS_QUEUE_URLを変更
[Service]
Environment="SQS_QUEUE_URL=https://sqs.ap-northeast-1.amazonaws.com/123456789012/new-queue"
```

---

## 9. デプロイ手順

### 9.1 前提条件

- RHEL 9（ec2-user）
- Python 3.x
- GPUインスタンス（NVIDIA GPU搭載）
- IAMロールがアタッチ済み
- SSHキーペア: `stw-ec2-key`（us-east-1 で作成済み）

### 9.2 インストール

```bash
# ローカルからEC2へファイル転送
scp -i ~/.ssh/stw-ec2-key.pem -r ./self-terminating-worker ec2-user@<EC2-IP>:~/stw

# EC2にSSH接続
ssh -i ~/.ssh/stw-ec2-key.pem ec2-user@<EC2-IP>

# Stage 1: システム更新
sudo ./stw/scripts/01-system-upgrade.sh
sudo reboot

# (再接続後) Stage 2: NVIDIAドライバ
sudo ./stw/scripts/02-nvidia-driver-setup.sh
sudo reboot

# (再接続後) Stage 3: GPU確認
./stw/scripts/03-verify-gpu.sh

# Stage 4: workerデプロイ
./stw/scripts/04-deploy-worker.sh

# 環境変数を設定
sudo vi /etc/systemd/system/translation-worker.service

# サービスを起動
sudo systemctl daemon-reload
sudo systemctl start translation-worker
```

### 9.3 動作確認

```bash
# サービス状態確認
sudo systemctl status translation-worker

# ログ確認
journalctl -u translation-worker -f

# テストメッセージ送信
aws sqs send-message \
  --queue-url $SQS_QUEUE_URL \
  --message-body '{
    "input_bucket": "test-input-bucket",
    "input_key": "uploads/2025/01/15/test.txt",
    "output_bucket": "test-output-bucket",
    "output_key": "translations/2025/01/15/test.txt"
  }'
```

---

## 10. 制限事項

### 10.1 現行バージョンの制限

- 単一EC2インスタンスのみ対応（スケールアウト非対応）
- DLQ（Dead Letter Queue）非対応
- 大容量ファイルの分割処理非対応
- CloudWatch Logsへの送信非対応

### 10.2 将来の拡張候補

- 複数ワーカーによるスケールアウト
- DLQによる失敗メッセージの保持
- チャンク分割による大容量ファイル対応
- CloudWatch Metricsによる監視
