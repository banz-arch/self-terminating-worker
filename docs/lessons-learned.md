# Lessons Learned - Self-Terminating Worker デプロイ

## 1. ディスク容量問題

### 問題
- 初期設定: EBS 50GB
- vLLM v0.11.0 image: ~15GB
- Qwen3-8B model: ~16GB
- システム + NVIDIA driver: ~30GB
- **結果**: ディスク100%でvLLM起動失敗

### 解決策
```python
# cdk/stw_cdk/worker_stack.py
volume_size=100,  # 50GB → 100GB に変更
```

### 教訓
- LLMモデル + コンテナイメージ + システムで **最低100GB** 必要
- 余裕を持って **150GB** を推奨（将来のモデル更新に備えて）

---

## 2. vLLM バージョン固定

### 問題
- `latest` タグは予告なく変更される可能性
- 本番環境での再現性が保証されない

### 解決策
```ini
# systemd/vllm.service
Environment="VLLM_VERSION=v0.11.0"
docker.io/vllm/vllm-openai:${VLLM_VERSION}
```

### 教訓
- 常に **バージョンを固定** する
- 環境変数で管理し、切り替え可能にする

---

## 3. モデル選択 (Qwen3-8B)

### 選択理由
- HuggingFace Token **不要**（Gated Modelではない）
- llamastack-demoで動作実績あり
- 8Bパラメータは A10G (24GB VRAM) に最適

### 設定
```ini
# systemd/vllm.service
Environment="VLLM_MODEL_ID=Qwen/Qwen3-8B"

# systemd/translation-worker.service
Environment="VLLM_MODEL=Qwen/Qwen3-8B"
```

### 注意点
- Tool calling使用時は `--tool-call-parser hermes` が必要
- 翻訳タスクのみの場合は不要

---

## 4. SELinux対応 (RHEL 9)

### 問題
- RHEL 9はSELinux enforcingモードがデフォルト
- Podmanコンテナからボリュームアクセスがブロックされる

### 解決策
```bash
# vllm.service ExecStart
--security-opt label=disable \     # SELinuxラベリング無効化
-v huggingface-cache:/root/.cache/huggingface:Z  # :Z サフィックス
```

### 教訓
- llamastack-demo の docker-compose.ec2.yaml を参考にした
- `:Z` サフィックスでSELinuxコンテキストを自動設定

---

## 4.5. SELinux + uv (Python venv)

### 問題
- `uv sync` はデフォルトで Python を `~/.local/share/uv/python/` にダウンロード
- `.venv/bin/python` は上記へのシンボリックリンク
- SELinux が systemd サービスから `~/.local/` へのアクセスをブロック
- エラー: `Failed to locate executable ... Permission denied` (exit code 203/EXEC)

### 解決策
**システム Python を使う**: `uv sync --python /usr/bin/python3.11`

```bash
# scripts/04-deploy-worker.sh
uv sync --python /usr/bin/python3.11
```

venv の python は `/usr/bin/python3.11` への symlink → SELinux OK

### 教訓
- uv にPython管理をさせず、システムPythonを指定するのが最もシンプル
- 複雑な `UV_PYTHON_INSTALL_DIR` 等の設定は不要
- RHEL 9 はデフォルトで Python 3.9。3.11 は `sudo dnf install python3.11` で追加インストール

---

## 4.6. NVIDIA UVM デバイス (再起動時)

### 問題
- EC2 インスタンス再起動後、`/dev/nvidia-uvm` が存在しない
- vLLM (Podman) 起動失敗: `failed to stat CDI host device "/dev/nvidia-uvm": no such file or directory`

### 原因
- NVIDIA UVM カーネルモジュールは起動時に自動ロードされない
- デバイスノードは明示的に作成が必要

### 解決策
**systemd サービス化**: `nvidia-uvm.service`

```ini
# systemd/nvidia-uvm.service
[Unit]
Description=Initialize NVIDIA UVM device nodes
Before=vllm.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/modprobe nvidia-uvm nvidia-modeset
ExecStart=/usr/bin/nvidia-modprobe -u -c=0

[Install]
WantedBy=multi-user.target
```

```ini
# systemd/vllm.service [Unit] セクション
After=network-online.target nvidia-uvm.service
Requires=nvidia-uvm.service
```

### 教訓
- GPU 使用サービスは nvidia-uvm.service に依存させる

---

## 5. CDKスタック依存関係

### 問題
```
Cannot update export StwWorkerStack:ExportsOutput... as it is in use by StwControllerStack
```
- EC2インスタンス入れ替え時、ControllerStackがWorkerStackのExportを参照していると更新失敗

### 解決策
1. ControllerStackを先に削除
2. WorkerStackを更新
3. ControllerStackを再デプロイ

### 教訓
- スタック間の依存関係を意識する
- 大きな変更（EC2入れ替え）は依存スタックを先に削除

---

## 6. SSH known_hosts

### 問題
- EC2インスタンス入れ替え後、同じEIPでも新しいホストキーになる
- SSH接続が `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!` でブロック

### 解決策
```bash
ssh-keygen -R <EC2_PUBLIC_IP>
ssh -o StrictHostKeyChecking=accept-new ...
```

---

## 7. セットアップスクリプト実行順序

### 正しい順序
```
Stage 1: 01-system-upgrade.sh → reboot（カーネル更新）
Stage 2: 02-nvidia-driver-setup.sh → reboot（dkms ドライバビルド）
Stage 3: 03-vllm-setup.sh（GPU確認 + Podman + vLLMイメージ）
         → sudo systemctl start vllm（モデルDL 5-10分）
Stage 4: 04-deploy-worker.sh（Python venv + systemd設定）
```

### 教訓
- **各Stage後のrebootを忘れない**
- Stage 3はGPU確認を含むため、nvidia-smiが動く状態で実行

---

## 8. 環境変数による設定管理

### 設計方針
- ハードコードを避け、環境変数で管理
- デフォルト値を提供しつつ、オーバーライド可能に

### 実装例
```bash
# scripts/03-vllm-setup.sh
VLLM_VERSION="${VLLM_VERSION:-v0.11.0}"
VLLM_MODEL_ID="${VLLM_MODEL_ID:-Qwen/Qwen3-8B}"
```

```ini
# systemd/vllm.service
Environment="VLLM_VERSION=v0.11.0"
Environment="VLLM_MODEL_ID=Qwen/Qwen3-8B"
```

---

## 9. SQS Queue URL 自動設定

### 問題
- translation-worker.serviceにSQS_QUEUE_URLのプレースホルダーがある
- 手動設定が必要で、忘れやすい

### 解決策
- 04-deploy-worker.shでAWS CLIを使用してSQS Queue URLを自動取得
- sedで自動置換

```bash
SQS_QUEUE_URL=$(aws sqs list-queues \
    --queue-name-prefix "self-terminating-worker-translation" \
    --query "QueueUrls[0]" \
    --output text)
```

---

## 10. Qwen3-8B の推論出力

### 現象
- Qwen3-8B は推論過程を `<think>...</think>` タグで出力
- 翻訳結果に推論プロセスが含まれる

### 出力例
```
<think>
Okay, the user wants me to translate...
...reasoning process...
</think>

This is a test. Please translate.
```

### 対応策 (未実装)
- worker.py で `<think>` タグを除去するパース処理追加
- または vLLM/プロンプトで推論出力を抑制

---

## 12. SELinux と systemd EnvironmentFile

### 問題
- `systemd/worker.env` を `/home/ec2-user/stw/` に配置
- systemd の `EnvironmentFile` で読み込もうとすると `Permission denied`

### 原因
- SELinux enforcing モードは systemd が `/home/ec2-user` 配下のファイルを読むことをブロック
- `/opt` 配下は許可される

### 解決策
全てのデプロイファイルを `/opt/stw/` に配置

```ini
# systemd/translation-worker.service
WorkingDirectory=/opt/stw
EnvironmentFile=/opt/stw/systemd/worker.env
ExecStart=/opt/stw/.venv/bin/python /opt/stw/src/worker/worker.py
```

### 教訓
- systemd サービスが読むファイルは `/opt` など SELinux が許可するパスに配置
- `/home/ec2-user` 配下はユーザー操作専用と割り切る

---

## 13. デプロイフロー簡略化 (中間コピー排除)

### 問題 (旧フロー)
```
scp → ~/stw/ → deploy.sh → /opt/stw/ にコピー
```
- 2段階のコピーが冗長
- コピー時に既存ファイルの権限問題が発生しやすい

### 解決策 (新フロー)
```
scp → /opt/stw/ (直接)
```

1. `01-system-upgrade.sh` で `/opt/stw` を ec2-user 所有で作成
2. scp で直接 `/opt/stw` にアップロード
3. デプロイスクリプトはコピー処理なしで uv sync + systemd 設定のみ

```bash
# ローカルから直接
scp -r . ec2-user@<IP>:/opt/stw/
ssh ec2-user@<IP> /opt/stw/scripts/04-deploy-worker.sh
```

### 教訓
- 中間ステップを減らすことでエラーポイントを削減
- AMI に `/opt/stw` を事前作成しておくとスムーズ

---

## 14. scp 上書き時の権限問題

### 問題
- `/opt/stw/src/` に既存ファイルがある状態で scp -r すると `Permission denied`
- 前回デプロイ時と異なるユーザー/グループで作成されたファイルが原因

### 解決策
```bash
# 既存ディレクトリを削除してからアップロード
ssh ec2-user@<IP> "sudo rm -rf /opt/stw/src /opt/stw/systemd /opt/stw/scripts"
scp -r src systemd scripts ec2-user@<IP>:/opt/stw/
```

### 教訓
- 再デプロイ時は既存ファイルの権限に注意
- `.venv` は保持したいので選択的に削除

---

## 15. EC2 アイドルタイムアウト

### 問題
- テスト中に EC2 が突然停止
- SSH タイムアウト

### 原因
- translation-worker の `IDLE_TIMEOUT_SECONDS=600` (10分)
- アイドル状態が続くと自動で `stop-instances` を呼び出す

### 対応
- テスト時は適宜ファイルをアップロードしてアイドルをリセット
- または `IDLE_TIMEOUT_SECONDS` を一時的に延長

### 教訓
- 自己終了機能は本番向けには有用だが、開発中は注意が必要

---

## 16. 動的 IP (Elastic IP 未割当)

### 問題
- EC2 stop/start 後に IP アドレスが変わる
- 以前の IP に接続しようとしてタイムアウト

### 原因
- Elastic IP が割り当てられていないインスタンスは起動のたびに新しい IP を取得

### 対応
```bash
# 最新の IP を取得
aws ec2 describe-instances --instance-ids <ID> \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```

### 教訓
- 開発中は IP 変更を想定した作業フローを
- 本番では Elastic IP を割り当てるか、DNS で管理

---

## 17. LLM プロンプトの限界

### 問題
- SYSTEM_PROMPT で「翻訳の代替案を書くな」と指示
- しかし LLM は依然として翻訳技法について言及

### 例
```
指示: "Do NOT write about translation alternatives or Japanese language correctness."
出力: "「주문번호」は日本語でも「ご注文番号」と表現されるが..."
```

### 教訓
- 「〜するな」という否定指示は完全には守られない
- 出力のポスト処理や、より具体的な肯定指示が必要な場合もある
- 100%の制御は期待しない

---

## 18. 環境変数ファイルのローカル管理

### 問題 (旧方式)
```bash
# SSH 後に手動で編集
ssh ec2-user@<IP>
vi /opt/stw/worker.env  # SQS_URL などを手入力
```

### 解決策 (新方式)
```bash
# ローカルで worker.env を準備
cp systemd/worker.env.template systemd/worker.env
vi systemd/worker.env  # SQS_URL などを設定

# scp で一括転送
scp -r . ec2-user@<IP>:/opt/stw/
```

### 教訓
- ローカルで設定を完結させてから転送する方がミスが少ない
- `.gitignore` に `worker.env` を追加して機密情報を保護

---

## 19. 今後の改善案

詳細は [BACKLOG.md](./BACKLOG.md) を参照。

主な項目:
1. Python 3.11 インストールのスクリプト化
2. `<think>` タグ除去
3. AMI作成
4. Slack通知有効化

---

## 参考リソース

- [llamastack-demo docker-compose.ec2.yaml](https://github.com/example/llamastack-demo)
- [vLLM Docker Hub](https://hub.docker.com/r/vllm/vllm-openai/tags)
- [Qwen3-8B HuggingFace](https://huggingface.co/Qwen/Qwen3-8B)
