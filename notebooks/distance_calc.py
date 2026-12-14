# Fabric Notebook: 駅 × 温泉の距離計算（半径3km / 5km / 10km集計）
#
# 前提:
#   Lakehouse (onsen_lakehouse) の Files に以下2ファイルをアップロード済みであること
#     - stations-master-2026-12-12.csv  (駅マスタ 1,849駅: station, lines, operators,
#                                        lat, lon, passengers_2024, passengers_2019)
#     - onsen-osm-union-2026-12-11.csv  (温泉ポイント 1,219件: name, lat, lon, ...)
#   Notebook に onsen_lakehouse がアタッチされていること
#
# 処理:
#   1. 緯度経度のバウンディングボックス（半径10km相当）で候補ペアを絞る
#   2. haversine 公式で直線距離 (km) を計算する
#   3. 駅ごとに onsen_3km / onsen_5km / onsen_10km /
#      nearest_onsen_km / nearest_onsen_name を集計する
#   4. Delta テーブル station_onsen_distance として保存する
#
# ローカル検証済み (2026-12-12): 同じ計算を Python で実行し、
# 既存集計 (station-onsen-preliminary-2026-12-12.csv) と
# 全1,849駅で onsen_3km / 5km / 10km・最寄り距離・最寄り温泉名が一致した。

from pyspark.sql import functions as F

# --- 1. 入力データの読み込み -------------------------------------------------

stations = (
    spark.read.option("header", True).option("inferSchema", True)
    .csv("Files/stations-master-2026-12-12.csv")
    .select(
        "station", "lines", "operators",
        F.col("lat").alias("station_lat"),
        F.col("lon").alias("station_lon"),
        "passengers_2024", "passengers_2019",
    )
)

onsen = (
    spark.read.option("header", True).option("inferSchema", True)
    .csv("Files/onsen-osm-union-2026-12-11.csv")
    .select(
        F.col("name").alias("onsen_name"),
        F.col("lat").alias("onsen_lat"),
        F.col("lon").alias("onsen_lon"),
    )
)

print(f"stations: {stations.count()}, onsen: {onsen.count()}")
# 期待値: stations: 1849, onsen: 1219

# --- 2. バウンディングボックスで候補を絞って距離計算 -------------------------
#
# 全組み合わせは 1,849 × 1,219 ≒ 225万件で cross join でも処理できるが、
# 半径10kmの外にあるペアを先に落としておく。
# 緯度1度 ≒ 110km（安全側に小さめの値を使う。111.32kmで割ると
# 境界付近の候補を落とすことがある）、経度1度 ≒ 110km × cos(緯度)。

MAX_RADIUS_KM = 10.0
KM_PER_DEGREE = 110.0

bbox_condition = (
    (F.abs(F.col("onsen_lat") - F.col("station_lat")) <= MAX_RADIUS_KM / KM_PER_DEGREE)
    & (
        F.abs(F.col("onsen_lon") - F.col("station_lon"))
        <= MAX_RADIUS_KM / (KM_PER_DEGREE * F.cos(F.radians(F.col("station_lat"))))
    )
)

pairs = stations.join(onsen, bbox_condition, "left")

# haversine 公式（地球半径 6371.0088 km）
EARTH_RADIUS_KM = 6371.0088
d_lat = F.radians(F.col("onsen_lat") - F.col("station_lat"))
d_lon = F.radians(F.col("onsen_lon") - F.col("station_lon"))
a = (
    F.pow(F.sin(d_lat / 2), 2)
    + F.cos(F.radians(F.col("station_lat")))
    * F.cos(F.radians(F.col("onsen_lat")))
    * F.pow(F.sin(d_lon / 2), 2)
)
pairs = pairs.withColumn(
    "distance_km",
    2 * EARTH_RADIUS_KM * F.asin(F.least(F.lit(1.0), F.sqrt(a))),
)

# --- 3. 駅ごとに集計 ---------------------------------------------------------

result = (
    pairs.groupBy(
        "station", "lines", "operators", "station_lat", "station_lon",
        "passengers_2024", "passengers_2019",
    )
    .agg(
        F.sum(F.when(F.col("distance_km") <= 3.0, 1).otherwise(0)).alias("onsen_3km"),
        F.sum(F.when(F.col("distance_km") <= 5.0, 1).otherwise(0)).alias("onsen_5km"),
        F.sum(F.when(F.col("distance_km") <= 10.0, 1).otherwise(0)).alias("onsen_10km"),
        F.round(F.min("distance_km"), 2).alias("nearest_onsen_km"),
        # 最寄り温泉の名前（距離が最小の行の onsen_name。無名の場合は null）
        F.min(F.struct("distance_km", "onsen_name")).getField("onsen_name")
        .alias("nearest_onsen_name"),
    )
    .withColumnRenamed("station_lat", "lat")
    .withColumnRenamed("station_lon", "lon")
)

# --- 4. Delta テーブルとして保存 ---------------------------------------------

result.write.format("delta").mode("overwrite").saveAsTable("station_onsen_distance")
print(f"saved station_onsen_distance: {result.count()} rows")
# 期待値: 1849 rows

# --- 5. 検証用表示 -----------------------------------------------------------

# 半径3km以内の温泉数が多い駅トップ10
display(
    result.orderBy(F.desc("onsen_3km"), F.desc("onsen_5km"))
    .select("station", "lines", "passengers_2024", "onsen_3km", "onsen_5km",
            "onsen_10km", "nearest_onsen_km", "nearest_onsen_name")
    .limit(10)
)

# 穴場ランキング上位駅のスポットチェック（既存集計との照合用）
# 期待値: 塔ノ沢 10件 / 大平台 12件 / 花水坂 9件 / 今池 7件
display(
    result.where(F.col("station").isin("塔ノ沢", "大平台", "花水坂", "今池"))
    .select("station", "lines", "passengers_2024", "onsen_3km", "onsen_5km",
            "onsen_10km", "nearest_onsen_km", "nearest_onsen_name")
    .orderBy(F.desc("onsen_3km"))
)
