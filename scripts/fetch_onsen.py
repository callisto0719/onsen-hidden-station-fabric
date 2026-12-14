#!/usr/bin/env python3
"""OpenStreetMap Overpass APIから温泉データを取得しCSVを作る。

取得条件（3条件のユニオン、重複はOSMのtype+idで除去）:
  1. bath:type=onsen
  2. natural=hot_spring（源泉）
  3. amenity=public_bath かつ bath:type が hot_spring / thermal
2026-12-11実測では1,219件（OSMは日々更新されるため件数は変動する）。
way・relationは重心座標（Overpassの out center）に変換する。

ライセンス: ODbL（© OpenStreetMap contributors）。OSM掲載分が前提。
出力: onsen-osm-union.csv
  osm_type,osm_id,name,lat,lon,amenity,tourism,place,natural,bath_type,source_flags
"""
import csv
import json
import sys
import urllib.parse
import urllib.request

ENDPOINT = "https://overpass-api.de/api/interpreter"
QUERY = """
[out:json][timeout:300];
area["ISO3166-1"="JP"][admin_level=2]->.jp;
(
  nwr["bath:type"="onsen"](area.jp);
  nwr["natural"="hot_spring"](area.jp);
  nwr["amenity"="public_bath"]["bath:type"~"^(hot_spring|thermal)$"](area.jp);
);
out center tags;
"""


def source_flags(tags):
    flags = []
    if tags.get("bath:type") == "onsen":
        flags.append("bath:type=onsen")
    if tags.get("natural") == "hot_spring":
        flags.append("natural=hot_spring")
    if tags.get("amenity") == "public_bath" and tags.get("bath:type") in (
        "hot_spring", "thermal",
    ):
        flags.append("amenity=public_bath+bath:type=" + tags["bath:type"])
    return ";".join(flags)


def main(out_path="onsen-osm-union.csv"):
    print("querying Overpass API (may take a while)")
    data = urllib.parse.urlencode({"data": QUERY}).encode()
    req = urllib.request.Request(
        ENDPOINT, data=data,
        headers={"User-Agent": "onsen-hidden-station-fabric/1.0"},
    )
    with urllib.request.urlopen(req, timeout=360) as resp:
        result = json.loads(resp.read())

    rows = {}
    for el in result["elements"]:
        tags = el.get("tags", {})
        if el["type"] == "node":
            lat, lon = el["lat"], el["lon"]
        else:
            center = el.get("center")
            if not center:
                continue
            lat, lon = center["lat"], center["lon"]
        rows[(el["type"], el["id"])] = [
            el["type"], el["id"], tags.get("name", ""), lat, lon,
            tags.get("amenity", ""), tags.get("tourism", ""),
            tags.get("place", ""), tags.get("natural", ""),
            tags.get("bath:type", ""), source_flags(tags),
        ]

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["osm_type", "osm_id", "name", "lat", "lon", "amenity",
                    "tourism", "place", "natural", "bath_type", "source_flags"])
        w.writerows(rows.values())
    named = sum(1 for r in rows.values() if r[2])
    print(f"onsen: {len(rows)} (named {named}) -> {out_path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "onsen-osm-union.csv")
