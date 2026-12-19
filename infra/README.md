# infra — Fabric 環境構築のコード化

手作業だった Fabric 環境構築を、スクリプトで再現できるようにしたものです。

| ファイル | 役割 |
|---|---|
| `capacity.bicep` | F2 容量の宣言（任意。既存容量の流用でも可） |
| `deploy.py` | 環境構築の本編（容量 resume → テナント設定 → ワークスペース → Lakehouse → CSV アップロード → Notebook 作成・実行 → セマンティックモデル → レポート投入 → 容量 suspend） |
| `fabric_ops.py` | 日常操作の再利用モジュール兼 CLI（容量の suspend / resume / status） |
| `config.example.json` | 設定例。コピーして `config.json` を作る |

## 前提（手作業が残る部分）

以下は初回のみ手作業です。スクリプトでは自動化していません。

1. Azure アカウント・サブスクリプション・支払い方法の用意
   （Spending Limit は ON のままにすること）。
2. Entra ID ユーザーの作成（個人メール単体では Fabric にサインインできない）。
3. そのユーザーへの Fabric 管理者ロールの付与（テナント設定変更に必須）。
4. `az login`（MFA あり）。実行のたびに対話ログインが必要です。
5. PBIR レポート雛形の初回取得（下記）。

また、テナント設定の変更は反映まで最大 15 分程度かかります。
設定名はテナントにより異なる場合があるため、失敗したら
`GET https://api.fabric.microsoft.com/v1/admin/tenantsettings` で
実名を確認して `config.json` の `tenant_settings` を直してください。

## 使い方

コマンドはすべてリポジトリ直下で実行します（取得スクリプトは
カレントディレクトリに CSV を出力し、`deploy.py` はリポジトリ直下の CSV を読むため）。

```bash
# 仮想環境を作って依存パッケージを入れる
# （Ubuntu / Debian で venv が使えない場合: sudo apt install python3-venv）
python3 -m venv .venv
source .venv/bin/activate   # 新しいターミナルを開くたびに実行
pip install -r requirements.txt

az login   # Entra ID ユーザーで

# 容量がまだなければ作成（既存流用なら不要）
az deployment group create \
  --resource-group rg-fabric-onsen \
  --template-file infra/capacity.bicep \
  --parameters adminUpn=<Entra IDユーザーのUPN>

cp infra/config.example.json infra/config.json   # subscription_id 等を自分の値に編集

# 入力 CSV を生成（リポジトリ直下に stations-master-all.csv 等ができる）
python3 scripts/fetch_stations.py
python3 scripts/fetch_onsen.py
python3 scripts/fetch_population_mesh.py

python3 infra/deploy.py --config infra/config.json --dry-run   # まず手順確認
python3 infra/deploy.py --config infra/config.json             # 実行（最後に自動で suspend）
```

`deploy.py` は名前で既存アイテムを検索して再利用するので、再実行しても
重複作成されません（Notebook はローカルの `notebooks/` の内容で定義を
上書き更新します）。失敗時も `finally` で容量を suspend して課金を止めます
（`--keep-running` 指定時のみ止めません）。

## 日常操作（fabric_ops.py）

こちらもリポジトリ直下で、仮想環境を有効にして実行します。

```bash
python3 infra/fabric_ops.py status  --config infra/config.json
python3 infra/fabric_ops.py resume  --config infra/config.json
python3 infra/fabric_ops.py suspend --config infra/config.json   # 使い終わったら必ず
```

F2 容量は稼働中のみ課金されます。レポートを見たいときだけ resume し、
見終わったら suspend する運用を想定しています。

## Power BI レポート（PBIR 雛形）

Azure Maps ビジュアルの定義をゼロから手書きするのは壊れやすいため、
`deploy.py` は雛形フォルダ `infra/report-template/` がある場合のみ
レポートを投入し、なければスキップしてその旨を表示します。

雛形の作り方（初回のみ）:

1. 既存レポート `onsen_map` を REST API の
   `getDefinition?format=PBIR` で取得する。
2. 展開したファイル群を `infra/report-template/` に置く。
3. `definition.pbir` 内のセマンティックモデル ID を
   `<semantic-model-id>` に置き換える（deploy 時に実 ID へ差し替えます）。
