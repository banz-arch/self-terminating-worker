# Backlog - Self-Terminating Worker

## 優先度: 中

### 2. Slack 通知の有効化（TODO）
- Discord 通知は実装済み
- Slack は未テスト

### 3. EC2 遷移中ステータスの対応強化

現状の Lambda は EC2 が `stopping` / `terminating` 状態の場合、ログ出力のみで待機しない。

**改善案:**
- `stopping` → 待機してから `start_instances` を再試行
- `terminating` → アラート通知（新規インスタンスのプロビジョニングが必要）
- Step Functions などで状態遷移を管理

---

## 優先度: 低

### 4. EBS 自動拡張
- ファイルシステム拡張スクリプト追加
```bash
growpart /dev/nvme0n1 1
xfs_growfs /
```

### 5. venv 配置場所の再検討
- 現状: `/opt/stw/.venv`
- システム Python 使用なら `~/stw/.venv` でも動く可能性
- 次回リファクタリングで検証

### 6. CloudWatch Logs 連携（デモ対象外）
- journald → CloudWatch へのログ転送設定
- サンプルの見通しが悪くなるため、デモでは対応しない

### 7. Auto Scaling 対応
- 複数ワーカーの競合処理検証
- SQS visibility timeout の調整

---

## 完了済み

### [User Story] EC2 停止状態からの自動起動

**As a** ユーザー
**I want** EC2が停止していてもS3アップロードで翻訳が完了する
**So that** コスト最適化のためEC2を常時起動しておく必要がない

**受け入れ条件:**
- [x] EC2 Worker が停止状態であることを確認
- [x] S3 input バケットにテストファイルをアップロード
- [x] Lambda が EC2 起動を指示（非同期、待機せず return）
- [x] Lambda が SQS にメッセージを送信
- [x] EC2 が起動完了後、translation-worker が自動起動
- [x] Worker が SQS からメッセージを取得・翻訳実行
- [x] S3 output バケットに翻訳ファイル（日本語）が作成される

**完了日:** 2025-12-08

---

### [User Story] S3→Lambda→SQS→Worker End-to-End テスト

**As a** ユーザー
**I want** S3にファイルを置くだけで翻訳が完了する
**So that** 手動でSQSメッセージを送信しなくて良い

**前提条件:**
- EC2 Worker は起動済み状態

**受け入れ条件:**
- [x] S3 input バケットに日本語ファイルをアップロード
- [x] Lambda が ObjectCreated イベントで起動
- [x] Lambda が SQS にメッセージを送信
- [x] Worker が SQS からメッセージを取得
- [x] Worker が vLLM で翻訳を実行
- [x] S3 output バケットに翻訳ファイル（英語）が作成される

**完了日:** 2025-12-08

---

- [x] Python 3.11 インストールをスクリプト化 (`01-system-upgrade.sh`)
- [x] SELinux + uv 問題の解決 (システム Python 使用)
- [x] nvidia-uvm.service 作成 (再起動時対応)
- [x] End-to-End 翻訳テスト成功（手動 SQS メッセージ送信）
- [x] lessons-learned.md 更新
- [x] Ministral 8B Instruct へモデル移行 (Qwen3-8B `<think>` タグ問題解決)
- [x] 多言語→日本語 翻訳シナリオ変更 (デモ向け)
- [x] 多言語翻訳テスト成功 (英語/中国語/韓国語/フランス語)
- [x] AMI 作成 - デプロイ時間短縮
- [x] Discord 通知実装 (Slack は TODO)
