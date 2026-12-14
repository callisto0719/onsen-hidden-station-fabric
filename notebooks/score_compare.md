# Notebookコード（記事掲載用に整理、2026-12-12）

Fabricワークスペース「穴場温泉ランキング」、Lakehouse `onsen_lakehouse`、
Notebook `score_compare` で実際に実行したコードを、記事に載せられる形に整理したもの。
入力CSVはLakehouseの `Files/` にアップロード済み：
- `station-onsen-preliminary-2026-12-12.csv`（駅×温泉の突き合わせ結果、1,849駅）
- `onsen-osm-union-2026-12-11.csv`（OSM温泉1,219件）
- `station-onsen-population-2026-12-12.csv`（人口密度を追加した版）

## セル1：データ読み込みと件数確認

```python
from pyspark.sql import functions as F

stations = (spark.read.option("header", True).option("inferSchema", True)
            .csv("Files/station-onsen-preliminary-2026-12-12.csv"))
onsen = (spark.read.option("header", True).option("inferSchema", True)
         .csv("Files/onsen-osm-union-2026-12-11.csv"))
print("stations:", stations.count(), "onsen:", onsen.count())
# stations: 1849 onsen: 1219
```

## セル2：スコア案の比較（試行錯誤）

```python
scored = (stations
    # 素のスコア：極小駅（金野 1人/日）が圧勝してしまう
    .withColumn("score_raw", F.col("onsen_3km") / F.col("passengers_2024") * 1000)
    # 平滑化+100 / +500：分母に定数を足して極小駅の影響を弱める
    .withColumn("score_smooth100", F.col("onsen_3km") / (F.col("passengers_2024") + 100) * 1000)
    .withColumn("score_smooth500", F.col("onsen_3km") / (F.col("passengers_2024") + 500) * 1000)
    # 平方根：金野が1位のままだった
    .withColumn("score_sqrt", F.col("onsen_3km") / F.sqrt(F.col("passengers_2024"))))

cols = ["station", "lines", "passengers_2024", "onsen_3km"]
for c in ["score_raw", "score_smooth100", "score_smooth500", "score_sqrt"]:
    print(f"=== {c} top10")
    display(scored.orderBy(F.desc(c)).select(*cols, c).limit(10))
```

結果の要点：
- score_raw 1位は金野（飯田線、1人/日、温泉3件）
- score_smooth500 で1位塔ノ沢・2位大平台・5位花水坂と温泉地らしくなるが、
  阪堺線の大阪市内駅（銭湯・スパ密集）が3・4・6〜10位に残る

## セル3：人口密度補正＋都市部別枠＋下限50人（最終形）

```python
df = (spark.read.option("header", True).option("inferSchema", True)
      .csv("Files/station-onsen-population-2026-12-12.csv"))
print("rows:", df.count())  # 1849

scored = (df
    # 最終スコア = 平滑化+500 × 人口密度補正
    .withColumn("score_final",
                F.col("onsen_3km") / (F.col("passengers_2024") + 500) * 1000
                * 3000 / (3000 + F.col("pop_density_3km")))
    # 都市部フラグ：人口密度4,000人/km2以上（人口集中地区の基準）
    .withColumn("is_urban", F.col("pop_density_3km") >= 4000))

cols = ["station", "lines", "passengers_2024", "onsen_3km",
        "pop_density_3km", "nearest_onsen_name", "score_final"]

# 本ランキング：乗降客数50人/日以上（下位2.8%の外れ値を除外）
print("=== main ranking top20")
display(scored.filter(F.col("passengers_2024") >= 50)
        .orderBy(F.desc("score_final")).select(*cols).limit(20))

# 都市部別枠：銭湯密集駅は別枠で併記
print("=== urban separate top15")
display(scored.filter(F.col("is_urban"))
        .orderBy(F.desc("score_smooth500"))
        .select("station", "lines", "passengers_2024", "onsen_3km",
                "pop_density_3km", "score_smooth500").limit(15))
```

本ランキング上位：塔ノ沢・大平台・花水坂・紀伊天満・那智・飯坂温泉・医王寺前・宮ノ下・有馬口・松崎
都市部別枠上位：今池・北天下茶屋・今船・松田町・天神ノ森…（上位13件が大阪、14位に札幌・資生館小学校前）

## セル4：Deltaテーブルに保存（Power BI用）

```python
scored.write.mode("overwrite").format("delta").saveAsTable("station_onsen_scored")
print("saved", scored.count())  # saved 1849
```

保存後、Lakehouseからセマンティックモデルを作成し、Power BIレポートで
地図ビジュアル（緯度lat・経度lon・バブルサイズscore_final・ヒントstation）を配置する。
地図表示にはテナント設定「地図と塗り分け地図の画像」の有効化が必要（反映に約15分）。
