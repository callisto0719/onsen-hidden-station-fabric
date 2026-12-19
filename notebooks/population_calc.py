# Fabric Notebook: 駅周辺の人口密度集計（半径3km / 1km）
#
# 前提:
#   Lakehouse (onsen_lakehouse) の Files に以下をアップロード済みであること
#     - population-mesh.csv
#       (令和2年国勢調査 4次メッシュ 約500m、406,127件:
#        mesh_code, lat, lon, population。lat/lon はメッシュ中心座標)
#   Deltaテーブル station_onsen_distance が作成済みであること
#     (距離計算Notebookの出力。全9,081駅、onsen_3km / passengers_2024 を含む)
#   Notebook に onsen_lakehouse がアタッチされていること
#
# 処理:
#   1. 対象駅を onsen_3km > 0 かつ passengers_2024 >= 1 の1,849駅に絞る
#   2. 0.1度グリッドのセルキーで候補メッシュを絞ってから
#      バウンディングボックス + haversine 公式で直線距離 (km) を計算する
#   3. 駅ごとに半径3km・1km以内（メッシュ中心で判定）の人口合計
#      pop_3km / pop_1km と、円面積で割った人口密度
#      pop_density_3km / pop_density_1km を集計する
#   4. Delta テーブル station_population として保存する
#
# ローカル検証済み (2026-12-12): 同じ計算を Python で実行し、
# 既存集計 (station-onsen-population-2026-12-12.csv) と
# 全1,849駅で pop_3km・pop_density_3km が完全一致した（最大差0.0）。

import math

from pyspark.sql import functions as F

# --- 1. 入力データの読み込み -------------------------------------------------

stations = (
    spark.table("station_onsen_distance")
    .where((F.col("onsen_3km") > 0) & (F.col("passengers_2024") >= 1))
    .select(
        "station", "lines", "operators",
        F.col("lat").alias("station_lat"),
        F.col("lon").alias("station_lon"),
        "passengers_2024", "onsen_3km",
    )
)

mesh = (
    spark.read.option("header", True).option("inferSchema", True)
    .csv("Files/population-mesh.csv")
    .select(
        "mesh_code",
        F.col("lat").alias("mesh_lat"),
        F.col("lon").alias("mesh_lon"),
        "population",
    )
)

print(f"stations: {stations.count()}, mesh: {mesh.count()}")
# 期待値: mesh: 406127、stations: 1857（2026-12-19取得データ。2026-12-12時点は1849。OSM更新で変動）

# --- 2. グリッドセルで候補を絞って距離計算 -----------------------------------
#
# 全組み合わせは 1,849 × 406,127 ≒ 7.5億件になるため、まず0.1度
# （緯度方向で約11km）グリッドのセルキーで候補を絞る。半径3kmは
# 0.1度より小さいので、駅のセルとその周囲8セルを見れば十分。
# そのうえでバウンディングボックス（半径3km相当）でさらに絞る。
# 緯度1度 ≒ 110km（安全側に小さめの値を使う）、
# 経度1度 ≒ 110km × cos(緯度)。

stations_cells = (
    stations
    .withColumn("cell_lat", F.floor(F.col("station_lat") * 10).cast("int"))
    .withColumn("cell_lon", F.floor(F.col("station_lon") * 10).cast("int"))
    .withColumn(
        "neighbor_cells",
        F.flatten(F.transform(
            F.sequence(F.col("cell_lat") - 1, F.col("cell_lat") + 1),
            lambda la: F.transform(
                F.sequence(F.col("cell_lon") - 1, F.col("cell_lon") + 1),
                lambda lo: F.struct(la.alias("cell_lat"), lo.alias("cell_lon")),
            ),
        )),
    )
    .withColumn("cell", F.explode("neighbor_cells"))
    .select(
        "station", "lines", "operators", "station_lat", "station_lon",
        "passengers_2024", "onsen_3km",
        F.col("cell.cell_lat").alias("cell_lat"),
        F.col("cell.cell_lon").alias("cell_lon"),
    )
)

mesh_cells = mesh.withColumn(
    "cell_lat", F.floor(F.col("mesh_lat") * 10).cast("int")
).withColumn(
    "cell_lon", F.floor(F.col("mesh_lon") * 10).cast("int")
)

MAX_RADIUS_KM = 3.0
KM_PER_DEGREE = 110.0

bbox_condition = (
    (F.abs(F.col("mesh_lat") - F.col("station_lat")) <= MAX_RADIUS_KM / KM_PER_DEGREE)
    & (
        F.abs(F.col("mesh_lon") - F.col("station_lon"))
        <= MAX_RADIUS_KM / (KM_PER_DEGREE * F.cos(F.radians(F.col("station_lat"))))
    )
)

pairs = stations_cells.join(mesh_cells, ["cell_lat", "cell_lon"], "left").where(
    bbox_condition
)

# haversine 公式（地球半径 6371.0088 km）
EARTH_RADIUS_KM = 6371.0088
d_lat = F.radians(F.col("mesh_lat") - F.col("station_lat"))
d_lon = F.radians(F.col("mesh_lon") - F.col("station_lon"))
a = (
    F.pow(F.sin(d_lat / 2), 2)
    + F.cos(F.radians(F.col("station_lat")))
    * F.cos(F.radians(F.col("mesh_lat")))
    * F.pow(F.sin(d_lon / 2), 2)
)
pairs = pairs.withColumn(
    "distance_km",
    2 * EARTH_RADIUS_KM * F.asin(F.least(F.lit(1.0), F.sqrt(a))),
)

# --- 3. 駅ごとに集計 ---------------------------------------------------------
#
# 人口密度は円面積（半径3km: π×3² ≒ 28.27km²、半径1km: π ≒ 3.14km²）で割る。
# 海・山を含む面積で割るため、海沿い・山間の駅は密度が低めに出る。

result = (
    pairs.groupBy(
        "station", "lines", "operators", "station_lat", "station_lon",
        "passengers_2024", "onsen_3km",
    )
    .agg(
        F.sum(
            F.when(F.col("distance_km") <= 3.0, F.col("population")).otherwise(0)
        ).alias("pop_3km"),
        F.sum(
            F.when(F.col("distance_km") <= 1.0, F.col("population")).otherwise(0)
        ).alias("pop_1km"),
    )
    .withColumn(
        "pop_density_3km", F.round(F.col("pop_3km") / (math.pi * 9), 1)
    )
    .withColumn("pop_density_1km", F.round(F.col("pop_1km") / math.pi, 1))
    .withColumnRenamed("station_lat", "lat")
    .withColumnRenamed("station_lon", "lon")
)

# --- 4. Delta テーブルとして保存 ---------------------------------------------

result.write.format("delta").mode("overwrite").saveAsTable("station_population")
print(f"saved station_population: {result.count()} rows")
# 期待値: 1857 rows（2026-12-19取得データ。2026-12-12時点は1849 rows。OSM更新で変動）

# --- 5. 検証用表示 -----------------------------------------------------------

# 穴場ランキング上位駅と都市部別枠1位のスポットチェック（既存集計との照合用）
# 期待値: 塔ノ沢 pop_3km 3,959 / 密度140.0、大平台 3,956 / 140.0、
#         花水坂 20,010 / 707.7、今池（阪堺線）435,819 / 15,413.9
display(
    result.where(F.col("station").isin("塔ノ沢", "大平台", "花水坂", "今池"))
    .select(
        "station", "lines", "passengers_2024", "onsen_3km",
        "pop_3km", "pop_density_3km", "pop_1km", "pop_density_1km",
    )
    .orderBy(F.desc("pop_density_3km"))
)
