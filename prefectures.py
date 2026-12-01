"""47都道府県の表（コード・名前・ローマ字・地方）。アプリの core/Prefectures.kt と同じ並び。"""

PREFECTURES = [
    ("JP-01", "北海道", "hokkaido", "北海道"),
    ("JP-02", "青森県", "aomori", "東北"),
    ("JP-03", "岩手県", "iwate", "東北"),
    ("JP-04", "宮城県", "miyagi", "東北"),
    ("JP-05", "秋田県", "akita", "東北"),
    ("JP-06", "山形県", "yamagata", "東北"),
    ("JP-07", "福島県", "fukushima", "東北"),
    ("JP-08", "茨城県", "ibaraki", "関東"),
    ("JP-09", "栃木県", "tochigi", "関東"),
    ("JP-10", "群馬県", "gunma", "関東"),
    ("JP-11", "埼玉県", "saitama", "関東"),
    ("JP-12", "千葉県", "chiba", "関東"),
    ("JP-13", "東京都", "tokyo", "関東"),
    ("JP-14", "神奈川県", "kanagawa", "関東"),
    ("JP-15", "新潟県", "niigata", "中部"),
    ("JP-16", "富山県", "toyama", "中部"),
    ("JP-17", "石川県", "ishikawa", "中部"),
    ("JP-18", "福井県", "fukui", "中部"),
    ("JP-19", "山梨県", "yamanashi", "中部"),
    ("JP-20", "長野県", "nagano", "中部"),
    ("JP-21", "岐阜県", "gifu", "中部"),
    ("JP-22", "静岡県", "shizuoka", "中部"),
    ("JP-23", "愛知県", "aichi", "中部"),
    ("JP-24", "三重県", "mie", "近畿"),
    ("JP-25", "滋賀県", "shiga", "近畿"),
    ("JP-26", "京都府", "kyoto", "近畿"),
    ("JP-27", "大阪府", "osaka", "近畿"),
    ("JP-28", "兵庫県", "hyogo", "近畿"),
    ("JP-29", "奈良県", "nara", "近畿"),
    ("JP-30", "和歌山県", "wakayama", "近畿"),
    ("JP-31", "鳥取県", "tottori", "中国"),
    ("JP-32", "島根県", "shimane", "中国"),
    ("JP-33", "岡山県", "okayama", "中国"),
    ("JP-34", "広島県", "hiroshima", "中国"),
    ("JP-35", "山口県", "yamaguchi", "中国"),
    ("JP-36", "徳島県", "tokushima", "四国"),
    ("JP-37", "香川県", "kagawa", "四国"),
    ("JP-38", "愛媛県", "ehime", "四国"),
    ("JP-39", "高知県", "kochi", "四国"),
    ("JP-40", "福岡県", "fukuoka", "九州・沖縄"),
    ("JP-41", "佐賀県", "saga", "九州・沖縄"),
    ("JP-42", "長崎県", "nagasaki", "九州・沖縄"),
    ("JP-43", "熊本県", "kumamoto", "九州・沖縄"),
    ("JP-44", "大分県", "oita", "九州・沖縄"),
    ("JP-45", "宮崎県", "miyazaki", "九州・沖縄"),
    ("JP-46", "鹿児島県", "kagoshima", "九州・沖縄"),
    ("JP-47", "沖縄県", "okinawa", "九州・沖縄"),
]

BY_CODE = {c: (c, n, r, g) for c, n, r, g in PREFECTURES}
REGIONS = sorted({g for *_, g in PREFECTURES}, key=lambda g: [p[3] for p in PREFECTURES].index(g))


def resolve(words):
    """「群馬県」「群馬」「gunma」「JP-10」「10」「関東」「all」「全国」を、都道府県コードの一覧に直す。"""
    out = []
    for raw in words:
        w = raw.strip()
        if not w:
            continue
        lw = w.lower()
        if lw in ("all", "全国", "全部"):
            hit = [c for c, *_ in PREFECTURES]
        elif w.removesuffix("地方") in REGIONS:
            hit = [c for c, n, r, g in PREFECTURES if g == w.removesuffix("地方")]
        else:
            hit = []
            for c, n, r, g in PREFECTURES:
                short = n[:-1] if n != "北海道" else n
                if w in (c, c[3:], str(int(c[3:])), n, short) or lw == r:
                    hit = [c]
                    break
            if not hit:
                raise SystemExit(f"都道府県が分かりません: {raw}")
        for c in hit:
            if c not in out:
                out.append(c)
    return out
