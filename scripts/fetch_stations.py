#!/usr/bin/env python3
"""国土数値情報S12（駅別乗降客数）から全駅マスタCSVを作る。

取得元: 国土交通省 国土数値情報 駅別乗降客数データ S12-25（2024年度版、CC BY 4.0）
  https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-S12-2024.html
出力: stations-master-all.csv（9,081駅）
  station,lines,operators,lat,lon,passengers_2024,passengers_2019

集約方法:
  - グループコード S12_001g で集約（乗換駅を1駅にまとめる）
  - 駅名・座標はグループ内先頭地物のもの（座標は線データ座標の平均）
  - 路線名・運営者は出現順に「/」で結合し重複除去
  - 乗降客数は2024年度（S12_061、データ有無コードS12_059=1のみ）、
    2019年度（S12_041、S12_039=1のみ）。同一グループ内は最大値
  - 欠損駅も含める（空欄）
"""
import csv
import io
import json
import sys
import urllib.request
import zipfile
from collections import OrderedDict

URL = "https://nlftp.mlit.go.jp/ksj/gml/data/S12/S12-25/S12-25_GML.zip"
GEOJSON = "S12-25_GML/UTF-8/S12-25_NumberOfPassengers.geojson"


def main(out_path="stations-master-all.csv"):
    print(f"downloading {URL}")
    with urllib.request.urlopen(URL) as resp:
        data = resp.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        geojson = json.loads(z.read(GEOJSON))
    features = geojson["features"]
    print(f"features: {len(features)}")

    groups = OrderedDict()
    for feat in features:
        p = feat["properties"]
        code = p["S12_001g"]
        coords = feat["geometry"]["coordinates"]
        # LineString: [[lon, lat], ...] / MultiLineStringにも対応
        if feat["geometry"]["type"] == "MultiLineString":
            coords = [c for line in coords for c in line]
        lat = sum(c[1] for c in coords) / len(coords)
        lon = sum(c[0] for c in coords) / len(coords)
        g = groups.get(code)
        if g is None:
            g = groups[code] = {
                "station": p["S12_001"],
                "lines": [],
                "operators": [],
                "lat": lat,
                "lon": lon,
                "passengers_2024": None,
                "passengers_2019": None,
            }
        if p["S12_003"] not in g["lines"]:
            g["lines"].append(p["S12_003"])
        if p["S12_002"] not in g["operators"]:
            g["operators"].append(p["S12_002"])
        for year, val_key, flag_key in (
            ("passengers_2024", "S12_061", "S12_059"),
            ("passengers_2019", "S12_041", "S12_039"),
        ):
            if p.get(flag_key) == 1 and p.get(val_key) is not None:
                if g[year] is None or p[val_key] > g[year]:
                    g[year] = p[val_key]

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["station", "lines", "operators", "lat", "lon",
                    "passengers_2024", "passengers_2019"])
        for g in groups.values():
            w.writerow([
                g["station"], "/".join(g["lines"]), "/".join(g["operators"]),
                round(g["lat"], 5), round(g["lon"], 5),
                "" if g["passengers_2024"] is None else g["passengers_2024"],
                "" if g["passengers_2019"] is None else g["passengers_2019"],
            ])
    print(f"stations: {len(groups)} -> {out_path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "stations-master-all.csv")
