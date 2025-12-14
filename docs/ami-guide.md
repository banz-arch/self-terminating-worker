# AMI 作成・リストア ガイド

## 概要

Self-Terminating Worker の AMI を作成することで、次回以降のデプロイ時間を大幅に短縮できます。

| 項目 | ベースAMI | カスタムAMI |
|------|-----------|-------------|
| デプロイ時間 | 約30分 | 約5分 |
| vLLM起動時間 | 約5分（初回DL含む） | 約2分 |

---

## AMI 作成手順

### 1. EC2 インスタンスを停止

```bash
# インスタンス状態確認
aws ec2 describe-instances \
  --instance-ids i-0a0565d7d53b0fd07 \
  --profile stw-demo \
  --query 'Reservations[0].Instances[0].State.Name' \
  --output text

# 停止（running の場合）
aws ec2 stop-instances \
  --instance-ids i-0a0565d7d53b0fd07 \
  --profile stw-demo

# 停止完了を待機
aws ec2 wait instance-stopped \
  --instance-ids i-0a0565d7d53b0fd07 \
  --profile stw-demo
```

### 2. AMI 作成

```bash
# AMI 作成（日付付き名前）
aws ec2 create-image \
  --instance-id i-0a0565d7d53b0fd07 \
  --name "stw-worker-ami-$(date +%Y%m%d)" \
  --description "Self-Terminating Worker with vLLM (Ministral 8B), Python 3.11, systemd services" \
  --no-reboot \
  --profile stw-demo

# 出力例: { "ImageId": "ami-xxxxxxxxxxxxxxxxx" }
```

### 3. タグ付け

```bash
aws ec2 create-tags \
  --resources ami-xxxxxxxxxxxxxxxxx \
  --tags Key=Name,Value=stw-worker-ami Key=Project,Value=self-terminating-worker \
  --profile stw-demo
```

### 4. AMI 作成完了を確認

```bash
# 状態確認（pending → available になるまで待機）
aws ec2 describe-images \
  --image-ids ami-xxxxxxxxxxxxxxxxx \
  --profile stw-demo \
  --query 'Images[0].[State,Name,CreationDate]' \
  --output text

# 完了まで待機（数分かかる）
aws ec2 wait image-available \
  --image-ids ami-xxxxxxxxxxxxxxxxx \
  --profile stw-demo
```

---

## AMI からのリストア手順

### 1. CDK で AMI ID を指定

`cdk/stw_cdk/worker_stack.py` を編集:

```python
# 変更前（ベース AMI を使用）
machine_image=ec2.MachineImage.latest_amazon_linux2023(
    cpu_type=ec2.AmazonLinuxCpuType.X86_64,
),

# 変更後（カスタム AMI を使用）
machine_image=ec2.MachineImage.generic_linux({
    "us-east-1": "ami-xxxxxxxxxxxxxxxxx",  # 作成した AMI ID
}),
```

### 2. CDK デプロイ

```bash
cd cdk
AWS_PROFILE=stw-demo CDK_DEFAULT_ACCOUNT=$(aws sts get-caller-identity --profile stw-demo --query Account --output text) \
  uv run cdk deploy StwWorkerStack
```

### 3. 起動確認

```bash
# インスタンス起動
aws ec2 start-instances \
  --instance-ids <NEW_INSTANCE_ID> \
  --profile stw-demo

# SSH 接続
ssh -i ~/.ssh/stw-ec2-key.pem ec2-user@<ELASTIC_IP>

# サービス状態確認
sudo systemctl status vllm
sudo systemctl status translation-worker
```

---

## 作成済み AMI 一覧

| AMI ID | 作成日 | 説明 |
|--------|--------|------|
| `ami-xxxxxxxxxxxxxxxxx` | 2025-12-08 | Ministral 8B, Python 3.11, systemd 設定済み |

---

## 注意事項

### AMI 作成時
- **停止状態推奨**: 実行中でも作成可能だが、データ整合性のため停止状態を推奨
- **EBS スナップショット**: AMI 作成時に EBS スナップショットも自動作成される
- **作成時間**: 通常 5-10 分程度

### リストア時
- **SQS_QUEUE_URL**: CDK がデプロイ時に自動設定
- **Elastic IP**: 既存の Elastic IP は別インスタンスに関連付けが必要
- **IAM ロール**: CDK が同じロールを再作成

### コスト
- **AMI 保存**: EBS スナップショット料金のみ（約 $0.05/GB/月）
- **不要な AMI**: 定期的に削除を推奨

---

## トラブルシューティング

### AMI 作成が失敗する
```bash
# 詳細ステータス確認
aws ec2 describe-images \
  --image-ids ami-xxxxxxxxxxxxxxxxx \
  --profile stw-demo \
  --query 'Images[0].StateReason'
```

### リストア後にサービスが起動しない
```bash
# ログ確認
sudo journalctl -u vllm -n 50
sudo journalctl -u translation-worker -n 50

# 手動起動
sudo systemctl start vllm
sudo systemctl start translation-worker
```
