# Self-Terminating Worker パターン - 設計理解

このドキュメントは、draft配下の手書き設計図（JPEG）を読み解いた内容をまとめたものです。

---

## 1. システム構成（7ページ目）

### コンポーネント一覧

| コンポーネント | サービス | 役割 |
|---------------|---------|------|
| コンテンツ | S3 | 入力ファイルの格納場所 |
| コントローラ | Lambda | EC2起動判定・キュー送信 |
| ワーカー | EC2 | vLLMを使った実処理 |
| キュー | SQS | タスクのバッファリング |
| コンテキスト | S3 | 処理結果の格納場所 |

### 処理フロー

#### ユーザーAのケース（最初のリクエスト）
1. ユーザーAがS3にファイルをアップロード
2. S3イベント「object created」が発火
3. Lambda（コントローラ）が起動
4. **起動判定**: EC2が起動していなければ起動する
5. ワーカー（EC2）が起動し、vLLMが立ち上がる

#### ユーザーBのケース（後続リクエスト）
1. ユーザーBがS3にファイルをアップロード
2. S3イベント「object created」が発火
3. Lambda処理:
   - **1. 読取**: S3からファイル情報を取得
   - **2. 送信**: SQSキューにメッセージを送信
4. 既存のワーカーがキューからタスクを取得して処理

#### ワーカーの動作
- キューからメッセージを**繰り返し実行**（ポーリング）
- 処理完了時:
  - 結果をS3（コンテキスト）に保存
  - **Slack通知**（※同期的に通知）
- **一定時間経過**後、アイドル状態が続くと**停止状態**へ移行
- 停止時も**Slack通知**

---

## 2. CDKスタックの構成（実装版）

### 3スタック構成

本プロジェクトでは、以下の3スタック構成で実装:

```
cdk/
├── app.py                    # CDKエントリポイント
└── stw_cdk/
    ├── vpc_stack.py          # Stack 1: VPC
    ├── worker_stack.py       # Stack 2: Worker (depends on VPC)
    └── controller_stack.py   # Stack 3: SQS/S3 (depends on EC2)
```

### Stack 1: VpcStack

- VPC（1 AZ、NATなし）
- パブリックサブネット
- インターネットゲートウェイ

### Stack 2: WorkerStack（VpcStackに依存）

- **EC2インスタンス**: RHEL 9、GPU対応インスタンス
- **Elastic IP**: 固定IP
- **Security Group**: SSH (22) のみ許可
- **IAM Role**: EC2用ロール（ControllerStackで権限追加）

### Stack 3: ControllerStack（WorkerStackに依存）

- **SQSキュー**: 翻訳タスクキュー
- **S3バケット（入力）**: 翻訳元ファイル格納
- **S3バケット（出力）**: 翻訳結果格納
- **IAMポリシー**: EC2ロールに追加する権限

### スタック間の依存関係

```
VpcStack
    ↓
WorkerStack (vpc = VpcStack.vpc)
    ↓
ControllerStack (ec2_role = WorkerStack.ec2_role)
```

### 応用例
- **Slackチャネル連携**: チャネルを選定して送ればデモがスムーズに
- **Cyberduck S3クライアント**: 翻訳したいファイルを格納、信頼メール申込み

---

## 3. キューに格納される情報（4ページ目）

### SQSメッセージ構造

```json
{
  "変換元URL": "https://xx.box.com/xxxxx",
  "変換元ファイル名": "xx-report-2015/201.txt",
  "変換元フォルダ名": "xx/yy/zz"
}
```

#### 省略可能なフィールド（カッコ内は今回省略）
- 変換元種類
- 依頼者
- 変換元言語

#### Body（ファイル内容）
- `Hello world!` のようなテキスト
- **S3から直接取得**する設計（メッセージには含めない）

---

## 4. ディレクトリ構成（実装版）

```
self-terminating-worker/
├── README.md                           # プロジェクト説明
├── CLAUDE.md                           # Claude Code用コンテキスト
├── docs/                               # ドキュメント
│   ├── architecture-understanding.md   # アーキテクチャ理解
│   ├── design-specification.md         # 技術仕様書
│   └── draft/                          # 手書き設計図
├── src/
│   └── worker/
│       ├── worker.py                   # メインワーカースクリプト
│       └── pyproject.toml              # Python依存関係
├── systemd/
│   ├── translation-worker.service      # Workerサービス
│   └── vllm.service                    # vLLM Podmanサービス
├── scripts/                            # EC2セットアップスクリプト
│   ├── 01-system-upgrade.sh            # Stage 1: システム更新
│   ├── 02-nvidia-driver-setup.sh       # Stage 2: NVIDIAドライバ
│   ├── 03-vllm-setup.sh                # Stage 3: vLLM Podmanセットアップ
│   └── 04-deploy-worker.sh             # Stage 4: workerデプロイ
└── cdk/                                # AWS CDK
    ├── app.py                          # CDKエントリポイント
    ├── cdk.json                        # CDK設定
    ├── pyproject.toml                  # CDK依存関係
    ├── .env.example                    # 環境変数テンプレート
    └── stw_cdk/
        ├── vpc_stack.py                # VPCスタック
        ├── worker_stack.py             # Workerスタック
        ├── controller_stack.py         # コントローラスタック
        └── user_data.sh                # EC2ユーザーデータ
```

### EC2セットアップフロー

GPU版の実行フロー（2回の再起動が必要）:

```
SSH接続
    ↓
sudo ./scripts/01-system-upgrade.sh
    ↓
sudo reboot
    ↓
(再接続)
    ↓
sudo ./scripts/02-nvidia-driver-setup.sh
    ↓
sudo reboot
    ↓
(再接続)
    ↓
sudo ./scripts/03-vllm-setup.sh    # GPU確認 + vLLM Podmanセットアップ
    ↓
sudo systemctl start vllm          # vLLM起動（初回はモデルDL 5-10分）
    ↓
./scripts/04-deploy-worker.sh      # Workerデプロイ
    ↓
sudo systemctl start translation-worker
```

### 注意点・検討事項
1. **workerは持っているところが多い**ので分けておいた方が良い
2. **一度設定すれば次回以降のイメージ作成過程**をそのまま設定として残せる
3. **Secrets Manager経由**にしていきたい（認証情報管理）

---

## 5. 確定事項（実装決定）

以下は議論を経て確定した仕様です。

### 5.1 スコープ

| 項目 | 決定 |
|------|------|
| 構成 | 単一AWSアカウント（クロスアカウントではない） |
| スケール | PoC、1台固定（スケールアウトは今回スコープ外） |
| 言語 | 日本語→英語のみ |

### 5.2 技術仕様

| 項目 | 決定 |
|------|------|
| vLLM API | `/v1/chat/completions` |
| vLLM systemdサービス名 | `vllm.service` |
| EC2停止方法 | `ec2:StopInstances`（terminateではなくstop） |
| アイドルタイムアウト | 600秒（10分） |
| SQS可視性タイムアウト | 600秒 |

### 5.3 S3構成

| 項目 | 決定 |
|------|------|
| バケット構成 | 入力/出力を分離（再帰処理回避） |
| パス構造 | 入力と出力で同じパス構造をミラー |

### 5.4 通知

| 項目 | 決定 |
|------|------|
| 通知タイミング | 翻訳完了時のみ（停止時は不要） |
| 通知方法 | Slack Webhook |
| Webhook URL取得 | Secrets Manager |

### 5.5 対象外（今回実装しない）

- DLQ（Dead Letter Queue）
- CloudWatch Logs連携
- スケールアウト
- 翻訳以外の処理

---

## 6. 実装ファイル一覧

| ファイル | 説明 |
|----------|------|
| `src/worker/worker.py` | メインワーカースクリプト（DUMMY_MODE対応） |
| `src/worker/pyproject.toml` | Python依存関係 |
| `systemd/translation-worker.service` | systemdユニットファイル（RHEL 9対応） |
| `systemd/vllm.service` | vLLM Podmanコンテナ用systemdユニット |
| `scripts/01-system-upgrade.sh` | Stage 1: システム更新 |
| `scripts/02-nvidia-driver-setup.sh` | Stage 2: NVIDIAドライバ |
| `scripts/03-vllm-setup.sh` | Stage 3: vLLM Podmanセットアップ |
| `scripts/04-deploy-worker.sh` | Stage 4: workerデプロイ |
| `cdk/app.py` | CDKエントリポイント |
| `cdk/stw_cdk/vpc_stack.py` | VPCスタック |
| `cdk/stw_cdk/worker_stack.py` | Workerスタック |
| `cdk/stw_cdk/controller_stack.py` | コントローラスタック |
| `docs/design-specification.md` | 技術仕様書 |

---

## 理解のポイント

1. **単一アカウント構成**: 今回はクロスアカウントではない
2. **S3イベント駆動**: ファイルアップロードをトリガーにLambdaが起動
3. **スケールゼロ**: アイドルタイムアウト後に自動停止（stop）でコスト削減
4. **Slack通知**: 翻訳完了時のみ通知
5. **ゴールデンイメージ**: vLLMまでは起動済み、workerのsystemdサービスを追加
