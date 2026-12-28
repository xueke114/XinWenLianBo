#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "pypinyin==0.56.0",
# ]
# ///
"""补全《新闻联播》时长数据集，支持单日或整月。

用法:
    uv run --no-project fetch_month.py 2026-12-28
    uv run --no-project fetch_month.py 2026-12 [--through YYYY-MM-DD] [--dry-run]

流程:
  1. https://tv.cctv.com/lm/xwlb/day/YYYYMMDD.shtml 找到当天完整版节目页
  2. 节目页取 guid，调 getHttpVideoInfo.do 拿到总时长与 tag
  3. tag 中前两个姓名即当日主播（左、右），用拼音转成 anchors.csv 的「姓-名」拼写
     遇到新主播时自动追加到 anchors.csv，性别与生日留空待人工补充
  4. duration = round(总时长秒数 / 60)，按日期去重追加到 duration.csv
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from pypinyin import lazy_pinyin

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ANCHORS_CSV = os.path.join(BASE_DIR, "anchors.csv")
DURATION_CSV = os.path.join(BASE_DIR, "duration.csv")
DOUBLE_SURNAMES = {"欧阳", "司马", "上官", "诸葛", "东方", "夏侯", "皇甫", "尉迟", "公孙", "慕容"}
# 多音字姓氏在人名中的读音，覆盖 pypinyin 的默认值
SURNAME_READINGS = {"曾": "zeng", "解": "xie", "查": "zha", "单": "shan", "仇": "qiu",
                    "朴": "piao", "区": "ou", "乐": "yue", "任": "ren", "华": "hua"}


def anchor_name(zh):
    """中文姓名 -> 「姓-名」，如 王音棋 -> Wang-YinQi。"""
    if not re.fullmatch(r"[\u4e00-\u9fff]{2,4}", zh):
        raise ValueError(f"不是合法的中文姓名: {zh}")
    surname_len = 2 if zh[:2] in DOUBLE_SURNAMES else 1
    p = lazy_pinyin(zh)
    if surname_len == 1 and zh[0] in SURNAME_READINGS:
        p[0] = SURNAME_READINGS[zh[0]]
    surname = "".join(x.capitalize() for x in p[:surname_len])
    given = "".join(x.capitalize() for x in p[surname_len:])
    return f"{surname}-{given}"


def get(url, retries=3):
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read()
        except (urllib.error.HTTPError, urllib.error.URLError):
            if attempt == retries - 1:
                raise
            time.sleep(0.5 * (attempt + 1))


def fetch_day(dt):
    d = dt.strftime("%Y%m%d")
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
    tags = info.get("tag", "").split()[1:3]
    try:
        anchors = [anchor_name(t) for t in tags]
    except ValueError as e:
        print(f"无法识别 {d} 的主播: {e} (tag={info.get('tag')})", file=sys.stderr)
        return None
    return (f"{dt.year}", f"{dt.month:02d}", f"{dt.day:02d}", round(length / 60), anchors[0], anchors[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="单日 YYYY-MM-DD 或整月 YYYY-MM")
    ap.add_argument("--through", help="整月模式只补到此日期 YYYY-MM-DD（含），默认今天")
    ap.add_argument("--dry-run", action="store_true", help="只打印待补充行，不写 CSV")
    args = ap.parse_args()

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.target):
        dates = [datetime.date.fromisoformat(args.target)]
    elif re.fullmatch(r"\d{4}-\d{2}", args.target):
        y, m = map(int, args.target.split("-"))
        ndays = 31 if m in (1, 3, 5, 7, 8, 10, 12) else (30 if m != 2 else
                         (29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28))
        limit = datetime.date.fromisoformat(args.through) if args.through else datetime.date.today()
        dates = [datetime.date(y, m, d) for d in range(1, ndays + 1) if datetime.date(y, m, d) <= limit]
    else:
        ap.error("target 需为 YYYY-MM-DD 或 YYYY-MM")

    with open(DURATION_CSV) as fh:
        existing = {datetime.date(int(r[0]), int(r[1]), int(r[2]))
                    for r in list(csv.reader(fh))[1:]}
    todo = [dt for dt in dates if dt not in existing]
    if not todo:
        print("无缺失日期")
        return
    rows = []
    with ThreadPoolExecutor(max_workers=min(6, len(todo))) as ex:
        futs = {ex.submit(fetch_day, dt): dt for dt in todo}
        for f in as_completed(futs):
            try:
                r = f.result()
            except Exception as e:
                print(f"{futs[f]} 抓取失败: {e}", file=sys.stderr)
                continue
            if r:
                rows.append(r)
            else:
                print(f"未找到 {futs[f]} 的节目", file=sys.stderr)
    rows.sort()
    for r in rows:
        print(",".join(map(str, r)))
    if args.dry_run:
        return
    with open(ANCHORS_CSV) as fh:
        known = {r["name"] for r in csv.DictReader(fh)}
    new_anchors = sorted({a for r in rows for a in (r[4], r[5]) if a not in known})
    if new_anchors:
        with open(ANCHORS_CSV, "a") as fh:
            for a in new_anchors:
                fh.write(f"{a},,\n")
        print(f"新增主播到 anchors.csv（请补充 gender/birthday）: {', '.join(new_anchors)}", file=sys.stderr)
    with open(DURATION_CSV, "a") as fh:
        for r in rows:
            fh.write(",".join(map(str, r)) + "\n")


if __name__ == "__main__":
    main()
