#!/usr/bin/env python3
"""按日期补全《新闻联播》时长数据集。

用法:
    python3 fetch_month.py 2026-01 [--dry-run]

流程:
  1. https://tv.cctv.com/lm/xwlb/day/YYYYMMDD.shtml 找到当天完整版节目页
  2. 节目页取 guid，调 getHttpVideoInfo.do 拿到总时长与 tag
  3. tag 中前两个姓名即当日主播（左、右），映射为 anchors.csv 的拼写
  4. duration = round(总时长秒数 / 60)，按日期去重追加到 duration.csv
"""
import argparse
import csv
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ANCHORS = {
    "李梓萌": "Li-ZiMeng", "康辉": "Kang-Hui", "王音棋": "Wang-YinQi",
    "潘涛": "Pan-Tao", "宝晓峰": "Bao-XiaoFeng", "严於信": "Yan-YuXin",
    "郑丽": "Zheng-Li", "刚强": "Gang-Qiang", "海霞": "Hai-Xia",
}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read()


def fetch_day(ym, day):
    d = f"{ym.replace('-', '')}{day:02d}"
    html = get(f"https://tv.cctv.com/lm/xwlb/day/{d}.shtml").decode("utf-8", "ignore")
    links = re.findall(r"https://tv\.cctv\.com/\d{4}/\d{2}/\d{2}/VIDE[A-Za-z0-9]+\.shtml", html)
    if not links:
        return None
    page = get(links[0]).decode("utf-8", "ignore")
    m = re.search(r'guid\s*=\s*"([0-9a-f]{32})"', page)
    if not m:
        return None
    info = json.loads(get(f"https://vdn.apps.cntv.cn/api/getHttpVideoInfo.do?pid={m.group(1)}"))
    length = float(info["video"]["totalLength"])
    tags = [ANCHORS[t] for t in info.get("tag", "").split()[1:3] if t in ANCHORS]
    if len(tags) != 2:
        print(f"无法识别 {d} 的主播: {info.get('tag')}", file=sys.stderr)
        return None
    return (f"{ym[:4]}", f"{ym[5:]}", f"{day:02d}", round(length / 60), tags[0], tags[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("month", help="YYYY-MM，例如 2026-01")
    ap.add_argument("--dry-run", action="store_true", help="只打印待补充行，不写 CSV")
    args = ap.parse_args()
    y, m = map(int, args.month.split("-"))
    ndays = 31 if m in (1, 3, 5, 7, 8, 10, 12) else (30 if m != 2 else
                     (29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28))
    csv_path = os.path.join(BASE_DIR, "duration.csv")
    existing = {tuple(r[:3]) for r in list(csv.reader(open(csv_path)))[1:]}
    todo = [d for d in range(1, ndays + 1) if (str(y), f"{m:02d}", f"{d:02d}") not in existing]
    if not todo:
        print("无缺失日期")
        return
    rows = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch_day, args.month, d): d for d in todo}
        for f in as_completed(futs):
            r = f.result()
            if r:
                rows.append(r)
            else:
                print(f"未找到 {args.month}-{futs[f]:02d} 的节目", file=sys.stderr)
    rows.sort()
    for r in rows:
        print(",".join(map(str, r)))
    if not args.dry_run:
        with open(csv_path, "a") as fh:
            for r in rows:
                fh.write(",".join(map(str, r)) + "\n")


if __name__ == "__main__":
    main()
