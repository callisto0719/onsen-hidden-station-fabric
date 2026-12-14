#!/usr/bin/env python3
"""e-Stat令和2年国勢調査4次メッシュから人口メッシュCSVを作る。

取得元: 総務省統計局「令和2年国勢調査」地域メッシュ統計、
  4次メッシュ（約500m）「人口及び世帯」表T001101、人口（総数）T001101001
  https://www.e-stat.go.jp/gis/statmap-search/data?statsId=T001101&code=<第1次地域区画4桁>&downloadType=2&datum=2000
  レスポンスはZIP（中身は tblT001101H<区画>.txt、Shift_JIS、2行目が日本語ラベル）。
対象区画: 対象1,849駅（半径3km以内に温泉があり乗降1人/日以上）の
  半径3km円にかかる第1次地域区画68区画（下記SECTIONS）。
  区画コード = 緯度×1.5の整数部（2桁）＋（経度−100）の整数部（2桁）。
  各駅に半径3km分のバウンディングボックスを取り四隅・中心の区画を集めると68区画。
ライセンス: e-Stat利用規約（政府標準利用規約第2.0版準拠、CC BY 4.0互換）。
  出典表記＋「加工して作成」の明記が必要。
出力: population-mesh.csv（406,127件） mesh_code,lat,lon,population
  lat/lonは9桁メッシュコードから算出した中心座標。
"""
import csv
import io
import sys
import urllib.request
import zipfile

SECTIONS = (
    "3927 4630 4730 4731 4929 4930 4931 4932 5029 5030 5031 5032 5033 5034 "
    "5035 5036 5130 5131 5132 5133 5134 5135 5136 5232 5233 5234 5235 5236 "
    "5237 5238 5239 5332 5333 5334 5335 5336 5337 5338 5339 5340 5436 5437 "
    "5438 5439 5440 5536 5537 5538 5539 5540 5638 5639 5640 5739 5740 5840 "
    "5841 5940 6040 6041 6140 6141 6240 6340 6341 6440 6441 6442"
).split()

URL = ("https://www.e-stat.go.jp/gis/statmap-search/data"
       "?statsId=T001101&code={code}&downloadType=2&datum=2000")


def mesh_center(code):
    """9桁コード PP QQ S T U V W から中心座標を算出する。

    第4次区分Wは 1=南西、2=南東、3=北西、4=北東。
    4次メッシュの大きさは緯度15秒×経度22.5秒（約500m四方）。
    """
    pp, qq = int(code[0:2]), int(code[2:4])
    s, t, u, v, w = (int(code[i]) for i in range(4, 9))
    lat = pp * 2 / 3 + s / 12 + u / 120 + ((15 if w >= 3 else 0) + 7.5) / 3600
    lon = 100 + qq + t / 8 + v / 80 + ((22.5 if w % 2 == 0 else 0) + 11.25) / 3600
    return round(lat, 7), round(lon, 7)


def main(out_path="population-mesh.csv"):
    rows = []
    for code in SECTIONS:
        url = URL.format(code=code)
        print(f"downloading section {code}")
        with urllib.request.urlopen(url, timeout=120) as resp:
            data = resp.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            name = [n for n in z.namelist() if n.endswith(".txt")][0]
            text = z.read(name).decode("shift_jis")
        lines = text.splitlines()
        header = lines[0].split(",")
        key_idx = header.index("KEY_CODE")
        pop_idx = header.index("T001101001")
        for line in lines[2:]:  # 2行目は日本語ラベル行
            if not line.strip():
                continue
            cols = line.split(",")
            mesh_code = cols[key_idx].strip()
            pop = cols[pop_idx].strip()
            if pop in ("*", ""):  # 秘匿・欠損
                pop = 0
            lat, lon = mesh_center(mesh_code)
            rows.append([mesh_code, lat, lon, int(pop)])

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["mesh_code", "lat", "lon", "population"])
        w.writerows(rows)
    total = sum(r[3] for r in rows)
    print(f"mesh: {len(rows)} total_population: {total} -> {out_path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "population-mesh.csv")
