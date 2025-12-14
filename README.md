# Self-Terminating Translation Worker

vLLMを使った日本語→英語翻訳をEC2上で実行し、アイドルタイムアウト後に自己停止するワーカーシステム。

## 概要

このプロジェクトは、コスト最適化されたGPU処理のための**Self-terminating Worker**パターンを実装しています。

### 設計パターン

1. **Queue-Based Load Leveling** - SQSキューがリクエスト送信者とGPUワーカーを分離
2. **Competing Consumers** - 複数ワーカーが共有キューからタスクをプル（スケール可能）
3. **Ephemeral Infrastructure** - アイドルタイムアウト後に自己停止（スケールゼロ）

### アーキテクチャ

```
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
                            │                 │  │  7. Notify          │   │
┌──────────────┐            │                 │  │  8. Self-stop       │   │
│  S3 Output   │<───────────┼─────────────────┼──│                     │   │
│    Bucket    │            │                 │  └─────────────────────┘   │
└──────────────┘            │                 └─────────────────────────────┘
                            │                              │
┌──────────────┐            │                              │
│Discord/Slack │<───────────┼──────────────────────────────┘
│   Webhook    │            │
└──────────────┘            │
                            │
┌──────────────┐            │
│   Secrets    │────────────┘ (Webhook URL取得)
│   Manager    │
└──────────────┘
```

## なぜ自己終了するのか？

GPUインスタンスは高額です：
- **g5.xlarge**: $1.006/時間 = **$724/月**（24時間稼働）
- 実際の翻訳作業: 1日数分〜数十分程度

**問題**: 稼働時間の95%以上がアイドル状態 → コストの無駄

**解決策**: Self-Terminating Worker パターン
- 10分間タスクがなければEC2を自動停止（terminate ではなく stop）
- 必要なときだけ起動（手動 or Lambda経由）
- **コスト削減: 95%以上**（$724/月 → $10〜30/月）

## vLLMとは

vLLMは大規模言語モデル(LLM)の高速推論エンジンです。

| 項目 | 説明 |
|------|------|
| **役割** | Qwenモデルを高速に実行 |
| **API** | OpenAI互換 `/v1/chat/completions` |
| **サービス** | systemd `vllm.service` として実行 |
| **ポート** | localhost:8000（EC2外部からはアクセス不可） |
| **起動時間** | モデルロードに3〜5分かかる |

workerはvLLMが起動するまで待機し、`/health` エンドポイントで準備完了を確認します。

## 前提条件

### EC2環境
- **OS**: RHEL 9
- **Python**: 3.x
- **vLLM**: `vllm.service`として動作中

### ローカル環境（CDKデプロイ用）

#### 0. uv のインストール（必須）

本プロジェクトはPythonパッケージ管理に [uv](https://github.com/astral-sh/uv) を使用します。

```bash
# Mac/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# 確認
uv --version
```

**uvを使う理由:**
- システムPythonから分離（OSの環境を汚さない）
- Pythonバージョンを明示的に固定（3.11）
- pip より10-100倍高速

#### 1. SSHキーペアの作成（必須・最初に実行）

1. AWSコンソール → EC2 → キーペア
2. 「キーペアを作成」をクリック
3. 設定:
   - 名前: `stw-ec2-key`
   - **リージョン: us-east-1**（EC2デプロイ先と一致必須）
   - 形式: .pem
4. ダウンロードしたファイルを保存:
   ```bash
   mv ~/Downloads/stw-ec2-key.pem ~/.ssh/
   chmod 600 ~/.ssh/stw-ec2-key.pem
   ```

#### 2. AWS CLIプロファイルの設定

```bash
aws configure --profile stw-demo
# AWS Access Key ID: <あなたのアクセスキー>
# AWS Secret Access Key: <あなたのシークレットキー>
# Default region name: us-east-1
# Default output format: json
```

確認:
```bash
aws sts get-caller-identity --profile stw-demo
```

#### 3. CDK環境のセットアップ

```bash
cd cdk
cp .env.example .env
# .env を編集してAWS_REGIONがSSHキーのリージョンと一致することを確認
```

## ディレクトリ構成

```
self-terminating-worker/
├── README.md                           # このファイル
├── CLAUDE.md                           # Claude Code用指示ファイル
│
├── docs/
│   ├── architecture-understanding.md   # アーキテクチャ理解
│   ├── design-specification.md         # 技術仕様書
│   └── draft/                          # 手書き設計図（JPEG）
│
├── src/
│   └── worker/
│       ├── worker.py                   # メインワーカースクリプト
│       └── pyproject.toml              # Python依存関係
│
├── systemd/
│   └── translation-worker.service      # systemdユニットファイル
│
├── scripts/
│   ├── 01-system-upgrade.sh            # Stage 1: システム更新（→再起動）
│   ├── 02-nvidia-driver-setup.sh       # Stage 2: NVIDIAドライバ（→再起動）
│   ├── 03-verify-gpu.sh                # Stage 3: GPU動作確認
│   └── 04-deploy-worker.sh             # Stage 4: workerデプロイ
│
└── cdk/                                # AWS CDKインフラ
    ├── app.py                          # CDKエントリーポイント
    ├── pyproject.toml                  # CDK依存関係
    ├── cdk.json                        # CDK設定
    └── stw_cdk/
        ├── vpc_stack.py                # VPC Stack
        ├── worker_stack.py             # Worker Stack
        └── controller_stack.py         # Controller Stack (SQS/S3/Lambda)
```

## クイックスタート

### 1. CDKでインフラをデプロイ

```bash
cd cdk
uv sync
source .venv/bin/activate

# VPCをデプロイ（1回のみ）
cdk deploy StwVpcStack --profile stw-demo

# Workerをデプロイ
cdk deploy StwWorkerStack --profile stw-demo

# SQS/S3/Lambdaをデプロイ
cdk deploy StwControllerStack --profile stw-demo
```

### 2. EC2にファイル転送・セットアップ

```bash
# ローカルからEC2へプロジェクトファイルを転送
scp -i ~/.ssh/stw-ec2-key.pem -r src/ systemd/ scripts/ \
    ec2-user@<elastic-ip>:~/stw/

# SSH接続
ssh -i ~/.ssh/stw-ec2-key.pem ec2-user@<elastic-ip>

# Stage 1: システム更新
cd ~/stw
sudo ./scripts/01-system-upgrade.sh
sudo reboot

# (再接続後) Stage 2: NVIDIAドライバ
cd ~/stw
sudo ./scripts/02-nvidia-driver-setup.sh
sudo reboot

# (再接続後) Stage 3: GPU確認
cd ~/stw
./scripts/03-verify-gpu.sh

# Stage 4: workerデプロイ
./scripts/04-deploy-worker.sh
```

### 3. サービスを起動

```bash
sudo systemctl start translation-worker
sudo journalctl -u translation-worker -f
```

### 4. SQS_QUEUE_URLの設定

CDKデプロイ後、キューURLを取得して設定します:

```bash
# ローカルでキューURLを取得
aws sqs get-queue-url \
  --queue-name stw-translation-queue \
  --profile stw-demo \
  --query 'QueueUrl' \
  --output text
```

出力例: `https://sqs.us-east-1.amazonaws.com/123456789012/stw-translation-queue`

EC2で環境変数を設定:
```bash
sudo systemctl edit translation-worker
```

以下を追加:
```ini
[Service]
Environment="SQS_QUEUE_URL=https://sqs.us-east-1.amazonaws.com/123456789012/stw-translation-queue"
```

反映:
```bash
sudo systemctl daemon-reload
sudo systemctl restart translation-worker
```

## 環境変数

| 変数名 | 必須 | デフォルト | 説明 |
|--------|------|------------|------|
| `SQS_QUEUE_URL` | Yes | - | SQSキューURL |
| `AWS_REGION` | No | `us-east-1` | AWSリージョン |
| `VLLM_MODEL` | No | `qwen` | vLLMモデル名 |
| `IDLE_TIMEOUT_SECONDS` | No | `600` | アイドルタイムアウト（秒） |
| `SLACK_SECRET_NAME` | No | - | Secrets Managerのシークレット名 |
| `VLLM_STARTUP_TIMEOUT` | No | `600` | vLLM起動待機タイムアウト（秒） |
| `DUMMY_MODE` | No | `false` | `true`で翻訳をスキップ（入力をそのまま返す） |

## SQSメッセージフォーマット

```json
{
  "input_bucket": "translation-input-bucket",
  "input_key": "uploads/2025/01/15/document.txt",
  "output_bucket": "translation-output-bucket",
  "output_key": "translations/2025/01/15/document.txt"
}
```

## 動作確認：E2Eテスト

### Step 1: テストファイルをS3にアップロード

```bash
# テスト用の日本語ファイルを作成
echo "こんにちは、世界！これはテストです。" > /tmp/test.txt

# S3にアップロード（バケット名はCDK出力を確認）
aws s3 cp /tmp/test.txt s3://stw-input-<ACCOUNT_ID>/test/hello.txt \
  --profile stw-demo
```

### Step 2: SQSメッセージを送信

```bash
# キューURLを取得
SQS_URL=$(aws sqs get-queue-url --queue-name stw-translation-queue \
  --profile stw-demo --query 'QueueUrl' --output text)

# メッセージを送信
aws sqs send-message \
  --queue-url $SQS_URL \
  --message-body '{
    "input_bucket": "stw-input-<ACCOUNT_ID>",
    "input_key": "test/hello.txt",
    "output_bucket": "stw-output-<ACCOUNT_ID>",
    "output_key": "test/hello.txt"
  }' \
  --profile stw-demo
```

### Step 3: ログを監視

```bash
ssh -i ~/.ssh/stw-ec2-key.pem ec2-user@<ELASTIC_IP>
sudo journalctl -u translation-worker -f
```

期待される出力:
```
INFO - Received message: abc123...
INFO - Downloaded 24 bytes from s3://stw-input-.../test/hello.txt
INFO - Translation complete (24 chars -> 35 chars)
INFO - Uploaded to s3://stw-output-.../test/hello.txt
INFO - Slack notification sent (if configured)
```

### Step 4: 結果を確認

```bash
aws s3 cp s3://stw-output-<ACCOUNT_ID>/test/hello.txt - \
  --profile stw-demo
```

出力例: `Hello, world! This is a test.`

### ログ確認

```bash
# リアルタイムログ
sudo journalctl -u translation-worker -f

# 過去1時間のログ
sudo journalctl -u translation-worker --since "1 hour ago"

# エラーのみ
sudo journalctl -u translation-worker | grep ERROR
```

### サービス操作

```bash
sudo systemctl start translation-worker   # 起動
sudo systemctl stop translation-worker    # 停止
sudo systemctl restart translation-worker # 再起動
sudo systemctl status translation-worker  # 状態確認
```

## 開発・デバッグ

### ダミーモードで動作確認

vLLMなしで動作確認する場合：

```bash
# 環境変数を設定
export DUMMY_MODE=true
export SQS_QUEUE_URL=https://sqs.ap-northeast-1.amazonaws.com/xxx/translation-queue

# 直接実行
python src/worker/worker.py
```

### ローカルテスト

```bash
cd src/worker
uv sync
source .venv/bin/activate

# モックでテスト
DUMMY_MODE=true python worker.py
```

## トラブルシューティング

### SSHが接続できない: "Permission denied (publickey)"

```bash
# キーのパーミッション確認
ls -la ~/.ssh/stw-ec2-key.pem
# → -rw------- (600) であること

# 修正
chmod 600 ~/.ssh/stw-ec2-key.pem
```

**原因**: SSHキーのリージョンがEC2と異なる可能性。キーはEC2と同じリージョンで作成必須。

### vLLMが起動しない

```bash
# vLLMサービスの状態確認
sudo systemctl status vllm
sudo journalctl -u vllm -n 100

# GPU認識確認
nvidia-smi

# メモリ確認（Qwenは~10GB必要）
free -h
```

**原因**: GPUメモリ不足、NVIDIA ドライバ未インストール

### SQSからメッセージを受信できない

```bash
# IAMロールの確認
aws sts get-caller-identity

# キューへのアクセス確認
aws sqs receive-message --queue-url $SQS_QUEUE_URL

# キューURLの確認
echo $SQS_QUEUE_URL
```

**原因**: SQS_QUEUE_URL未設定、IAMロールに権限なし

### workerがすぐに停止する

```bash
# サービス状態確認
sudo systemctl status translation-worker

# 詳細ログ確認
sudo journalctl -u translation-worker -n 50
```

**原因**: SQS_QUEUE_URL未設定、Python依存関係不足

### EC2が自動停止しない

```bash
# workerが動作中か確認
sudo systemctl status translation-worker

# アイドルタイムアウトログを確認
sudo journalctl -u translation-worker | grep -i idle

# インスタンスIDの確認
curl -s http://169.254.169.254/latest/meta-data/instance-id

# 停止権限の確認
aws ec2 stop-instances --instance-ids <instance-id> --dry-run
```

**原因**: workerがクラッシュ、IAMロールにec2:StopInstances権限なし

## Slack通知の設定

翻訳完了時にSlack通知を受け取るには、以下の設定が必要です。

### 1. Slack Appの作成

1. [Slack API](https://api.slack.com/apps) にアクセス
2. 「Create New App」→「From scratch」を選択
3. App名（例: `translation-worker`）とワークスペースを選択
4. 「Incoming Webhooks」を有効化
5. 「Add New Webhook to Workspace」でチャンネルを選択
6. 生成されたWebhook URLをコピー

### 2. Secrets Managerにシークレットを作成

```bash
aws secretsmanager create-secret \
  --name translation-worker/slack-webhook \
  --secret-string '{"webhook_url":"<YOUR_SLACK_WEBHOOK_URL>"}' \
  --region us-east-1 \
  --profile stw-demo
```

### 3. systemdサービスに環境変数を設定

```bash
sudo systemctl edit translation-worker
```

以下を追加:
```ini
[Service]
Environment="SLACK_SECRET_NAME=translation-worker/slack-webhook"
```

```bash
sudo systemctl daemon-reload
sudo systemctl restart translation-worker
```

## CDKスタックの削除

スタックを削除する際は、依存関係の逆順で削除します。

### 全スタックを削除

```bash
cd cdk

# 1. Controllerスタック削除（SQS/S3）
cdk destroy StwControllerStack --profile stw-demo

# 2. Workerスタック削除（EC2/EIP）
cdk destroy StwWorkerStack --profile stw-demo

# 3. VPCスタック削除
cdk destroy StwVpcStack --profile stw-demo
```

### 一括削除

```bash
cdk destroy --all --profile stw-demo
```

### 注意事項

- S3バケットにオブジェクトがある場合、削除前に空にする必要があります
- Elastic IPは削除されるため、再デプロイ時にIPアドレスが変わります
- Secrets Managerのシークレットは別途削除が必要です:
  ```bash
  aws secretsmanager delete-secret \
    --secret-id translation-worker/slack-webhook \
    --force-delete-without-recovery \
    --region us-east-1 \
    --profile stw-demo
  ```

## コスト見積もり

### EC2インスタンス費用（us-east-1）

| インスタンス | GPU | 時間単価 | 月額(24h稼働) | 用途 |
|-------------|-----|---------|--------------|------|
| t3.small | なし | $0.026 | $19 | テスト(DUMMY_MODE) |
| g4dn.xlarge | T4 | $0.526 | $379 | 小規模モデル |
| **g5.xlarge** | A10G | **$1.006** | **$724** | **本番推奨** |

### コスト削減効果

**シナリオ: 1日10回の翻訳ジョブ（各1分）**
- 実稼働時間: 10分 + アイドル待機10分 = 20分/日
- 月間稼働: 約10時間 = **$10/月**
- **削減率: 98%**（vs 24時間稼働の$724/月）

### その他費用

| サービス | 費用 | 備考 |
|----------|------|------|
| Elastic IP | $0.005/時間 | EC2停止中のみ課金 |
| S3 | $0.023/GB/月 | ストレージ費用 |
| SQS | 無料 | 100万リクエスト/月まで |

## systemdサービス設定

translation-workerはsystemdサービスとして動作します。

### サービスファイルの場所

```
/etc/systemd/system/translation-worker.service
```

### 主要な設定項目

| 項目 | 設定値 | 説明 |
|------|--------|------|
| `After` | `network.target vllm.service` | ネットワークとvLLMの後に起動 |
| `User` | `ec2-user` | 実行ユーザー |
| `WorkingDirectory` | `/home/ec2-user/stw` | 作業ディレクトリ |
| `Restart` | `on-failure` | 失敗時のみ再起動 |
| `RestartSec` | `10` | 再起動までの待機秒数 |

### 環境変数の設定方法

サービスの環境変数を追加・変更するには:

```bash
# オーバーライドファイルを編集
sudo systemctl edit translation-worker
```

エディタが開くので、以下の形式で追加:
```ini
[Service]
Environment="SQS_QUEUE_URL=https://sqs.us-east-1.amazonaws.com/..."
Environment="SLACK_SECRET_NAME=translation-worker/slack-webhook"
```

設定を反映:
```bash
sudo systemctl daemon-reload
sudo systemctl restart translation-worker
```

### オーバーライドファイルの確認

```bash
# 設定内容を確認
sudo systemctl cat translation-worker

# オーバーライドファイルの場所
cat /etc/systemd/system/translation-worker.service.d/override.conf
```

## Worker更新手順

デプロイ後にworker.pyを更新する場合:

### 1. ファイルを転送

```bash
# ローカルから更新ファイルを転送
scp -i ~/.ssh/stw-ec2-key.pem src/worker/worker.py \
    ec2-user@<ELASTIC_IP>:/home/ec2-user/stw/src/worker/
```

### 2. サービスを再起動

```bash
ssh -i ~/.ssh/stw-ec2-key.pem ec2-user@<ELASTIC_IP>

# サービス停止 → 起動
sudo systemctl restart translation-worker

# ログで正常起動を確認
sudo journalctl -u translation-worker -f
```

### 3. 依存関係の更新（必要な場合）

```bash
# pyproject.tomlも更新した場合
cd /home/ec2-user/stw/src/worker
source ../../venv/bin/activate
uv sync
sudo systemctl restart translation-worker
```

## AMI作成（ゴールデンイメージ）

セットアップ済みEC2からAMIを作成すると、次回デプロイ時の起動時間を短縮できます。

### AMI作成タイミング

以下の完了後にAMI作成を推奨:
1. `01-system-upgrade.sh` 実行完了
2. `02-nvidia-driver-setup.sh` 実行完了
3. `nvidia-smi` でGPU認識確認済み
4. vLLMインストール・動作確認済み

### AMI作成コマンド

```bash
# EC2を停止（推奨・整合性のため）
aws ec2 stop-instances --instance-ids <INSTANCE_ID> --profile stw-demo

# AMI作成
aws ec2 create-image \
  --instance-id <INSTANCE_ID> \
  --name "stw-worker-$(date +%Y%m%d)" \
  --description "Self-Terminating Worker with vLLM and NVIDIA driver" \
  --profile stw-demo

# 作成状況確認
aws ec2 describe-images --owners self --profile stw-demo \
  --query 'Images[*].[ImageId,Name,State]' --output table
```

### 作成済みAMIを使う

`cdk/stw_cdk/worker_stack.py` でAMI IDを直接指定:

```python
# 自動AMI検索の代わりに、作成済みAMIを指定
machine_image = ec2.MachineImage.generic_linux({
    "us-east-1": "ami-xxxxxxxxxxxxxxxxx"  # 作成したAMI ID
})
```

## 制限事項（現行バージョン）

- 単一EC2インスタンスのみ対応（スケールアウト非対応）
- DLQ（Dead Letter Queue）非対応
- 大容量ファイルの分割処理非対応
- CloudWatch Logsへの送信非対応

## ライセンス

Private

## 参考資料

- [技術仕様書](docs/design-specification.md)
- [アーキテクチャ理解](docs/architecture-understanding.md)
