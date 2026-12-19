# 穴場温泉駅ランキング（Microsoft Fabric）

全国9,081駅と温泉1,219件の距離計算、人口密度集計、穴場スコア算出を
Microsoft Fabric（Lakehouse / Notebook / Power BI）で実行したコードと成果物です。

- 解説記事（Zenn）：[作った経緯、スコアの考え方、結果](https://zenn.dev/callisto/articles/fabric-onsen-hidden-station)
- 地図：[穴場温泉駅マップ](https://muse.ai/s/xue-chang-wen-quan-yi-matupu-xcxj75txixun096/1g83hj8I0kO7iaOczQ9Ke0y3aKbMDaCSSIkgMHO-3gw)（1,849駅を都道府県・路線で絞り込み可能）

## 穴場スコア

本ランキング（乗降客数50人/日以上・人口密度4,000人/km²未満、583駅）:

```
score = 温泉数（半径3km） / (乗降客数 + 500) × 1000 × 3000 / (3000 + 人口密度)
```

都市部別枠（人口密度4,000人/km²以上、1,218駅）は平滑化スコア
`温泉数 / (乗降客数 + 500) × 1000` の順です。

上位は塔ノ沢・大平台・花水坂（本ランキング）、今池（都市部別枠）でした。

駅数・順位は2026-12-12時点のデータによるものです。温泉データ（OSM）は日々更新されるため、
再実行すると件数が変わることがあります（2026-12-19取得データでは温泉1,221件、
対象1,857駅、本ランキング591駅、都市部別枠1,218駅）。

## 仕組み

```mermaid
flowchart TD
    S12["国土数値情報 S12<br/>駅・乗降客数"] --> CSV
    OSM["OpenStreetMap<br/>温泉"] --> CSV
    ES["e-Stat 国勢調査<br/>人口メッシュ"] --> CSV
    CSV["scripts/fetch_*.py<br/>CSV 3件"] -->|infra/deploy.py| LH

    subgraph Fabric["Microsoft Fabric（F2容量）"]
        LH["Lakehouse Files/"] --> D["distance_calc<br/>駅と温泉の距離"]
        D --> P["population_calc<br/>駅周辺の人口密度"]
        LH --> P
        D --> S["score_calc<br/>穴場スコア"]
        P --> S
        S --> M["セマンティックモデル"]
        M --> R["Power BI レポート<br/>Azure Maps"]
    end
```

詳しい図は [docs/architecture-diagram.html](docs/architecture-diagram.html)（ダウンロードしてブラウザで開く）にあります。

## 構成

- `scripts/fetch_stations.py` — 国土数値情報S12から全駅マスタ
  `stations-master-all.csv`（9,081駅）を作る。
- `scripts/fetch_onsen.py` — Overpass APIで温泉3条件ユニオン
  `onsen-osm-union.csv` を作る（2026-12-11実測1,219件。OSM更新で件数は変動）。
- `scripts/fetch_population_mesh.py` — e-Stat国勢調査メッシュ68区画から
  `population-mesh.csv`（406,127件）を作る。
- `notebooks/distance_calc.py` — 駅×温泉の距離計算（bbox絞り込み＋haversine）。
  全駅9,081×温泉1,219件から、半径3km以内に温泉があり乗降データのある1,849駅を抽出。
- `notebooks/population_calc.py` — e-Stat国勢調査メッシュ（406,127件）から
  駅半径3kmの人口・人口密度を集計（0.1度グリッドセルで候補を絞る）。
- `notebooks/score_calc.py` — 穴場スコア計算と本ランキング／都市部別枠の出力。
- `notebooks/score_compare.md` — スコア案比較の試行錯誤メモ。
- `data/onsen-ranking-final.csv` — 確定ランキング（本ランキング上位30＋都市部別枠上位15）。
- `docs/architecture-diagram.html` — 仕組み図（ブラウザで開けるHTML版）。

## 再現手順

1. データ取得（ローカル、Python標準ライブラリのみ）:
   ```
   python3 scripts/fetch_stations.py
   python3 scripts/fetch_onsen.py
   python3 scripts/fetch_population_mesh.py
   ```
   期待件数: 駅9,081 / 温泉約1,219（OSM更新で変動）/ 人口メッシュ406,127。
2. FabricワークスペースにLakehouseを作成し、CSV3件を `Files/` にアップロードする。
   （試用版が使えない場合はAzure最小F2容量。使わない間は一時停止して課金を止める）
3. Notebookを順に実行する:
   `distance_calc.py`（→ Delta `station_onsen_distance`、9,081行）→
   `population_calc.py`（→ Delta `station_population`、1,849行）→
   `score_calc.py`（→ 本ランキング583駅・都市部別枠1,218駅、
   Delta `station_onsen_scored`）。
   行数・駅数は2026-12-12時点のもので、OSMの更新により変動する。
   各コード末尾の期待値（塔ノ沢・大平台・花水坂／今池など）で照合できる。
4. Power BIで `station_onsen_scored` からセマンティックモデルを作成し、
   Azure Mapsビジュアル（緯度lat・経度lon・バブルサイズscore_final）で地図化する。
   テナント設定で地図ビジュアルとAzure Maps外部処理の有効化が必要（反映に約15分）。

## 環境構築のコード化（infra/）

上記の手作業（容量作成・ワークスペース/Lakehouse作成・CSVアップロード・
Notebook作成と実行・テナント設定・容量の一時停止/再開）は `infra/` の
スクリプトで自動化できます。詳細は [infra/README.md](infra/README.md)。

- `infra/deploy.py` — 環境構築の本編（冪等、`--dry-run` あり、最後に自動で容量停止）
- `infra/fabric_ops.py` — 容量の suspend / resume / status
- `infra/capacity.bicep` — F2容量の宣言

## データ出典

- 駅・乗降客数：国土数値情報「駅別乗降客数データ」S12（2024年度版、国土交通省、CC BY 4.0）
  https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-S12-2024.html
- 温泉：OpenStreetMap（© OpenStreetMap contributors、ODbL）。OSM掲載分が前提です。
- 人口：総務省統計局「令和2年国勢調査」地域メッシュ統計（e-Stat、政府標準利用規約第2.0版準拠）を加工して作成。

## ライセンス

- コードとドキュメント：[MIT License](LICENSE)
- データ：MIT License の対象外です。`data/onsen-ranking-final.csv` と、`scripts/` で
  取得・生成するCSVには、上記「データ出典」の各ライセンス・利用規約が適用されます。
  `data/onsen-ranking-final.csv` は OpenStreetMap 由来の温泉名・温泉数を含むため、
  [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) で提供します。

## 環境メモ

- Fabric試用版は新規テナントで利用できなかったため、Azure最小F2容量で構築。
- 容量は使わない間一時停止して課金を止める運用。
- Power BI地図はAzure Mapsビジュアルを使用（テナント設定の有効化が必要）。
