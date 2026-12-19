# Fabric Notebook: 穴場スコア計算とランキング出力
#
# 前提:
#   - distance_calc.py 実行済みで Delta テーブル station_onsen_distance があること
#     （全駅9,081行。station, lines, operators, lat, lon,
#       passengers_2024, passengers_2019, onsen_3km, onsen_5km, onsen_10km,
#       nearest_onsen_km, nearest_onsen_name）
#   - population_calc.py 実行済みで Delta テーブル station_population があること
#     （対象1,849駅。station, lines, operators, pop_3km, pop_1km,
#       pop_density_3km, pop_density_1km）
#
# スコア定義（2026-12-12確定）:
#   本ランキング（乗降50人/日以上・人口密度4,000人/km2未満、583駅）:
#     score_final = onsen_3km / (passengers_2024 + 500) * 1000
#                   * 3000 / (3000 + pop_density_3km)
#   都市部別枠（人口密度4,000人/km2以上、1,218駅）:
#     score_smooth500 = onsen_3km / (passengers_2024 + 500) * 1000 の順
#   対象は onsen_3km > 0 かつ passengers_2024 >= 1 の1,849駅。
#   乗降下限50人/日は本ランキングのみに適用する
#   （都市部別枠は下限なし。確定ランキングCSVと一致させるため）。
#
# ローカル検証: 同じ計算をPython（標準ライブラリ）で
# station-onsen-population-2026-12-12.csv に対して実行し、
# 本ランキング上位が塔ノ沢・大平台・花水坂、都市部別枠1位が今池になることと、
# 対象駅数 583 / 1,218 を確認済み。

from pyspark.sql import functions as F

# --- 1. 入力テーブルを結合 ---------------------------------------------------

distance = spark.table("station_onsen_distance").filter(
    (F.col("onsen_3km") > 0) & (F.col("passengers_2024") >= 1)
)
# onsen_3km・lat・lon などは distance 側にもあるため、重複列を除いて結合する
population = spark.table("station_population").select(
    "station", "lines", "operators",
    "pop_3km", "pop_1km", "pop_density_3km", "pop_density_1km",
)

# station + lines だけでは一意にならない（例: 大町 / 本線）ため operators も使う
df = distance.join(population, on=["station", "lines", "operators"], how="inner")
print(f"target stations: {df.count()}")
# 期待値: 1857（2026-12-19取得データ。2026-12-12時点は1849。OSM更新で変動）

# --- 2. スコア計算 -----------------------------------------------------------

scored = (
    df.withColumn(
        "score_smooth500",
        F.col("onsen_3km") / (F.col("passengers_2024") + 500) * 1000,
    )
    .withColumn(
        "score_final",
        F.col("onsen_3km") / (F.col("passengers_2024") + 500) * 1000
        * 3000 / (3000 + F.col("pop_density_3km")),
    )
    .withColumn("is_urban", F.col("pop_density_3km") >= 4000)
)

# --- 3. ランキング出力 -------------------------------------------------------

cols = ["station", "lines", "passengers_2024", "onsen_3km",
        "pop_density_3km", "nearest_onsen_name", "score_final"]

main = scored.filter(
    (F.col("passengers_2024") >= 50) & (~F.col("is_urban"))
).orderBy(F.desc("score_final"))
print(f"main ranking stations: {main.count()}")
# 期待値: 591（2026-12-19取得データ。2026-12-12時点は583。OSM更新で変動）
display(main.select(*cols).limit(30))
# 期待値: 1位 塔ノ沢 / 2位 大平台 / 3位 花水坂

urban = scored.filter(F.col("is_urban")).orderBy(F.desc("score_smooth500"))
print(f"urban separate stations: {urban.count()}")
# 期待値: 1218（2026-12-12時点と同じ。OSM更新で変動）
display(
    urban.select("station", "lines", "passengers_2024", "onsen_3km",
                 "pop_density_3km", "score_smooth500").limit(15)
)
# 期待値: 1位 今池（阪堺線）

# --- 4. Delta テーブルとして保存（Power BI用） -------------------------------

scored.write.format("delta").mode("overwrite").saveAsTable("station_onsen_scored")
print(f"saved station_onsen_scored: {scored.count()} rows")
# 期待値: 1857 rows（2026-12-19取得データ。2026-12-12時点は1849 rows。OSM更新で変動）
