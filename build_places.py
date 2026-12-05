#!/usr/bin/env python3
"""
お店のデータ（Overture Maps の places）を、都道府県ごとの検索用ファイルにする。

  python3 build_places.py --prefs 群馬県,埼玉県 --out ./out
  python3 build_places.py --prefs all --out ./out        # 47都道府県すべて
  python3 build_places.py --prefs 関東 --out ./out       # 地方でも指定できる

出力（out/ の中）:
  JP-10.db.gz など … 1都道府県につき1ファイル（SQLite を gzip で縮めたもの）
  manifest.json   … アプリが読む一覧（件数・大きさ・sha256・作った日・Overture の版）

ファイルの中身（アプリの PlaceData.kt と合わせる。変えるときは SCHEMA を上げる）:
  meta(k, v)  … schema / code / name / release / built_at / count
  place(id, name, key, yomi, cat, lat, lon)
  signal(id, name, lat, lon)  … 信号（OpenStreetMap）。name は交差点名（ない物は空）。2026-12 に追加（schema は 1 のまま、無い古いファイルもある）
    key  … 名前を照合用に整えたもの（normalize_key）
    yomi … 名前の読み（IPADIC。端末の Kuromoji と同じ辞書）を整えたもの
    lat, lon … 緯度・経度 × 100000 の整数

データの出典: Overture Maps Foundation（places は CDLA Permissive 2.0 / Apache 2.0）、
            OpenStreetMap contributors（信号・交差点名、ODbL）
"""
import argparse, datetime, gzip, hashlib, json, math, os, shutil, sqlite3, sys, time, unicodedata, urllib.parse, urllib.request

import pyarrow.compute as pc
from overturemaps import core
from shapely import wkb
from shapely.geometry import Point
from shapely.prepared import prep
from janome.tokenizer import Tokenizer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prefectures import BY_CODE, resolve  # noqa: E402

SCHEMA = 1
MIN_CONFIDENCE = 0.6
JAPAN_BBOX = (122.9, 24.0, 154.0, 45.6)

# 照合で無視する記号（アプリの Reading.kt の DROP と同じ）
DROP = set(" \t\r\n　・･-‐−–—ー～〜~'’\"“”()（）[]［］「」『』【】.,、。，．!！?？&＆/／:：;；_＿")


# 旧字体・異体字を今の字へ（アプリの Reading.kt の OLD/NEW と同じ表）
OLD = "國會澤濱邊邉齋齊髙﨑櫻廣龍藏壽與鐵驛嶋冨德惠禮實眞淺榮圓學舊來廳醫藝氣條團體當樂應縣區號舍寶賣讀黑將莊聲廣濟彌邨塚鷗槇瀨栁淵灣巖嶽峯埜"
NEW = "国会沢浜辺辺斎斉高崎桜広竜蔵寿与鉄駅島富徳恵礼実真浅栄円学旧来庁医芸気条団体当楽応県区号舎宝売読黒将荘声広済弥村塚鴎槙瀬柳渕湾巌岳峰野"
FOLD = str.maketrans(OLD, NEW)


def fold(s: str) -> str:
    """NFKC と、旧字体を今の字へ。読みを出す前にも使う"""
    return unicodedata.normalize("NFKC", s).translate(FOLD)


def normalize_key(s: str) -> str:
    """NFKC・旧字体の置き換え → 小文字 → ひらがなをカタカナ → 記号と空白を外す。アプリの Reading.key と同じ規則。"""
    s = fold(s).lower()
    out = []
    for ch in s:
        o = ord(ch)
        if 0x3041 <= o <= 0x3096:
            ch = chr(o + 0x60)
        if ch in DROP:
            continue
        out.append(ch)
    return "".join(out)


_tok = None


def reading(s: str) -> str:
    global _tok
    if _tok is None:
        _tok = Tokenizer()
    parts = []
    for t in _tok.tokenize(fold(s)[:80]):
        r = t.reading
        parts.append(t.surface if (not r or r == "*") else r)
    return normalize_key("".join(parts))


OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
UA = "taxi-navi-places/1.0 (+https://github.com/GROWS-UP/taxi-navi-places)"


def _dist(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1, math.sqrt(h)))


def fetch_signals(code):
    """OpenStreetMap の信号（highway=traffic_signals）を、その都道府県の範囲で取る。交差点名は name。
    同じ交差点の上下線で別の点になっていることが多いので、25m 以内は1つにまとめる（名前のある方を残す）。
    取れなければ None（データは信号なしで作る）。"""
    q = f'[out:json][timeout:300];area["ISO3166-2"="{code}"]["admin_level"="4"]->.a;node["highway"="traffic_signals"](area.a);out;'
    body = urllib.parse.urlencode({"data": q}).encode()
    for attempt in range(6):
        url = OVERPASS[attempt % len(OVERPASS)]
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=330) as r:
                els = json.loads(r.read().decode("utf-8")).get("elements", [])
            break
        except Exception as e:
            log(f"{code}: 信号の取得の失敗（{url.split('/')[2]}・{str(e)[:60]}）。少し待って次へ")
            time.sleep(20 + attempt * 20)
    else:
        return None
    pts = []
    for e in els:
        t = e.get("tags", {})
        name = (t.get("name:ja") or t.get("name") or "").strip()
        pts.append((e["lat"], e["lon"], name))
    pts.sort(key=lambda p: (p[2] == "", p[0]))  # 名前のある物を先に
    kept = []
    grid = {}
    for lat, lon, name in pts:
        cell = (round(lat * 1000), round(lon * 1000))
        near = [k for dx in (-1, 0, 1) for dy in (-1, 0, 1) for k in grid.get((cell[0] + dx, cell[1] + dy), [])]
        if any(_dist((lat, lon), (kept[k][0], kept[k][1])) < 25 for k in near):
            continue
        grid.setdefault(cell, []).append(len(kept))
        kept.append((lat, lon, name))
    return kept


def log(*a):
    print(datetime.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def region_polygons(codes, release):
    """都道府県の形（Overture の division_area、subtype=region・class=land）を取る。"""
    want = set(codes)
    found = {}
    # まず全国の範囲で、形を外した軽い列だけ読んで、各都道府県の範囲（bbox）を知る
    ds, flt = core._prepare_query("division_area", core._coerce_bbox(JAPAN_BBOX), release, None, None, True)
    f2 = (pc.field("subtype") == "region") & (pc.field("country") == "JP")
    if flt is not None:
        f2 = f2 & flt
    t = ds.to_table(columns=["region", "class", "bbox"], filter=f2).to_pylist()
    boxes = {}
    for r in t:
        if r["region"] in want and r.get("class") in ("land", None):
            b = r["bbox"]
            old = boxes.get(r["region"])
            boxes[r["region"]] = b if old is None else {
                "xmin": min(old["xmin"], b["xmin"]), "ymin": min(old["ymin"], b["ymin"]),
                "xmax": max(old["xmax"], b["xmax"]), "ymax": max(old["ymax"], b["ymax"])}
    for code in codes:
        b = boxes.get(code)
        if not b:
            raise SystemExit(f"{code} の形が見つかりません（Overture の版 {release}）")
        bbox = (b["xmin"], b["ymin"], b["xmax"], b["ymax"])
        ds, flt = core._prepare_query("division_area", core._coerce_bbox(bbox), release, None, None, True)
        f3 = (pc.field("subtype") == "region") & (pc.field("region") == code)
        if flt is not None:
            f3 = f3 & flt
        rows = ds.to_table(columns=["class", "geometry"], filter=f3).to_pylist()
        geoms = [wkb.loads(r["geometry"]) for r in rows if r.get("class") in ("land", None)] or \
                [wkb.loads(r["geometry"]) for r in rows]
        g = geoms[0]
        for x in geoms[1:]:
            g = g.union(x)
        found[code] = (bbox, g)
    return found


def prev_signals(prev_dir, code):
    """前の版のファイルから信号を読む（今回取れなかったときの代わり）"""
    if not prev_dir:
        return None
    gz = os.path.join(prev_dir, f"{code}.db.gz")
    if not os.path.exists(gz):
        return None
    tmp = gz + ".prev.db"
    try:
        with gzip.open(gz) as g, open(tmp, "wb") as f:
            shutil.copyfileobj(g, f)
        c = sqlite3.connect(tmp)
        rows = c.execute("select lat, lon, name from signal").fetchall()
        c.close()
        return [(la / 1e5, lo / 1e5, n) for la, lo, n in rows] or None
    except Exception:
        return None
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def build_one(code, bbox, geom, release, out_dir, prev_dir=None):
    _, name, _, _ = BY_CODE[code]
    t0 = time.time()
    ds, flt = core._prepare_query("place", core._coerce_bbox(bbox), release, None, None, True)
    cols = ["names", "confidence", "basic_category", "taxonomy", "bbox"]
    rows = ds.to_table(columns=cols, filter=flt).to_pylist()
    log(f"{name}: 範囲の中 {len(rows)} 件を取得（{time.time() - t0:.0f} 秒）")
    pg = prep(geom)
    tmp = os.path.join(out_dir, f"{code}.db.tmp")
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.execute("create table meta(k text primary key, v text)")
    con.execute("create table place(id integer primary key, name text not null, key text not null, "
                "yomi text not null, cat text, lat integer not null, lon integer not null)")
    data = []
    seen = set()
    for r in rows:
        c = r.get("confidence") or 0
        if c < MIN_CONFIDENCE:
            continue
        nm = ((r.get("names") or {}).get("primary") or "").strip()
        if not nm:
            continue
        b = r["bbox"]
        lon = (b["xmin"] + b["xmax"]) / 2
        lat = (b["ymin"] + b["ymax"]) / 2
        if not pg.contains(Point(lon, lat)):
            continue
        ilat, ilon = round(lat * 1e5), round(lon * 1e5)
        k = normalize_key(nm)
        dup = (k, ilat // 30, ilon // 30)  # 同じ名前で約30m以内の重なりは1つに
        if not k or dup in seen:
            continue
        seen.add(dup)
        cat = r.get("basic_category") or ((r.get("taxonomy") or {}).get("primary")) or ""
        data.append((len(data) + 1, nm, k, reading(nm), cat, ilat, ilon))
    con.executemany("insert into place values(?,?,?,?,?,?,?)", data)
    # 信号と交差点名（OpenStreetMap）
    con.execute("create table signal(id integer primary key, name text not null, lat integer not null, lon integer not null)")
    sig = fetch_signals(code)
    if sig is None:
        sig = prev_signals(prev_dir, code)
        if sig is not None:
            log(f"{name}: 信号は前の版の物を使用")
    if sig is not None:
        con.executemany("insert into signal values(?,?,?,?)",
                        [(i + 1, n, round(la * 1e5), round(lo * 1e5)) for i, (la, lo, n) in enumerate(sig)])
    con.execute("create index signal_lat on signal(lat)")
    con.execute("create index place_lat on place(lat)")
    nsig = len(sig) if sig is not None else -1
    log(f"{name}: 信号 {nsig} 件（うち交差点名あり {sum(1 for s in sig if s[2]) if sig else 0} 件）")
    built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {"schema": str(SCHEMA), "code": code, "name": name, "release": release,
            "built_at": built, "count": str(len(data)), "signals": str(nsig),
            "source": "Overture Maps Foundation (CDLA-Permissive-2.0 / Apache-2.0); OpenStreetMap contributors (ODbL)"}
    con.executemany("insert into meta values(?,?)", list(meta.items()))
    con.commit()
    con.execute("vacuum")
    con.close()
    gz = os.path.join(out_dir, f"{code}.db.gz")
    with open(tmp, "rb") as f, gzip.open(gz + ".tmp", "wb", 9) as g:
        shutil.copyfileobj(f, g)
    raw_size = os.path.getsize(tmp)
    os.remove(tmp)
    os.replace(gz + ".tmp", gz)
    h = hashlib.sha256(open(gz, "rb").read()).hexdigest()
    log(f"{name}: {len(data)} 件 → {os.path.basename(gz)} {os.path.getsize(gz) / 1e6:.1f}MB"
        f"（展開後 {raw_size / 1e6:.1f}MB、{time.time() - t0:.0f} 秒）")
    return {"code": code, "name": name, "file": os.path.basename(gz), "count": len(data), "signals": nsig,
            "bytes": os.path.getsize(gz), "raw_bytes": raw_size, "sha256": h,
            "release": release, "built_at": built}


def main():
    ap = argparse.ArgumentParser(description="都道府県ごとのお店データを作る")
    ap.add_argument("--prefs", required=True, help="群馬県,埼玉県 / 関東 / all など（カンマ区切り）")
    ap.add_argument("--out", required=True, help="出力先のフォルダ")
    ap.add_argument("--release", default=None, help="Overture の版（省略時は最新）")
    ap.add_argument("--prev", default=None, help="前の版の .db.gz があるフォルダ（信号が取れなかったときの代わり）")
    a = ap.parse_args()
    codes = resolve(a.prefs.replace("、", ",").split(","))
    os.makedirs(a.out, exist_ok=True)
    release = a.release or core.get_latest_release()
    log(f"Overture の版 {release}、対象 {len(codes)} 都道府県")
    polys = region_polygons(codes, release)
    mpath = os.path.join(a.out, "manifest.json")
    manifest = {"schema": SCHEMA, "prefs": []}
    if os.path.exists(mpath):
        try:
            manifest = json.load(open(mpath, encoding="utf-8"))
        except Exception:
            pass
    by = {p["code"]: p for p in manifest.get("prefs", [])}
    for code in codes:
        bbox, geom = polys[code]
        by[code] = build_one(code, bbox, geom, release, a.out, a.prev)
        time.sleep(5)  # 公開の Overpass に負担をかけない
        manifest = {"schema": SCHEMA, "release": release,
                    "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "source": "Overture Maps Foundation (CDLA-Permissive-2.0 / Apache-2.0); OpenStreetMap contributors (ODbL)",
                    "prefs": [by[c] for c in sorted(by)]}
        with open(mpath + ".tmp", "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1)
        os.replace(mpath + ".tmp", mpath)
    log("完了")


if __name__ == "__main__":
    main()
