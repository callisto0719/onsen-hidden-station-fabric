# 穴場温泉駅ランキング（Microsoft Fabric）

全国9,081駅と温泉1,219件の距離計算、人口密度集計、穴場スコア算出を
Microsoft Fabric（Lakehouse / Notebook / Power BI）で実行したコードと成果物です。

## 穴場スコア

本ランキング（乗降客数50人/日以上・人口密度4,000人/km²未満、583駅）:

```
score = 温泉数（半径3km） / (乗降客数 + 500) × 1000 × 3000 / (3000 + 人口密度)
```

都市部別枠（人口密度4,000人/km²以上、1,218駅）は平滑化スコア
`温泉数 / (乗降客数 + 500) × 1000` の順です。

上位は塔ノ沢・大平台・花水坂（本ランキング）、今池（都市部別枠）でした。

## 構成

- `notebooks/distance_calc.py` — 駅×温泉の距離計算（bbox絞り込み＋haversine）。
  全駅9,081×温泉1,219件から、半径3km以内に温泉があり乗降データのある1,849駅を抽出。
- `notebooks/population_calc.py` — e-Stat国勢調査メッシュ（406,127件）から
  駅半径3kmの人口・人口密度を集計（0.1度グリッドセルで候補を絞る）。
- `notebooks/score_compare.md` — スコア比較と最終ランキング算出のNotebookコード。
- `data/onsen-ranking-final.csv` — 確定ランキング（本ランキング上位30＋都市部別枠上位15）。

## データ出典

- 駅・乗降客数：国土数値情報「駅別乗降客数データ」S12（2024年度版、国土交通省、CC BY 4.0）
  https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-S12-2024.html
- 温泉：OpenStreetMap（© OpenStreetMap contributors、ODbL）。OSM掲載分が前提です。
- 人口：総務省統計局「令和2年国勢調査」地域メッシュ統計（e-Stat、政府標準利用規約第2.0版準拠）を加工して作成。

## 環境メモ

- Fabric試用版は新規テナントで利用できなかったため、Azure最小F2容量で構築。
- 容量は使わない間一時停止して課金を止める運用。
- Power BI地図はAzure Mapsビジュアルを使用（テナント設定の有効化が必要）。
