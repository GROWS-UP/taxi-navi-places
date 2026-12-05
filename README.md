# taxi-navi-places

タクシー用の自分仕様ナビ（Android）が端末の中で探す、お店・施設のデータ。
[Overture Maps](https://overturemaps.org/) の places を都道府県ごとに切り出し、名前と読み（カタカナ）を付けた SQLite にしている。

## 取り方（アプリ）
設定の「お店のデータ」で都道府県を選び、「選んだ都道府県の取得」。置き場の URL は
`https://github.com/GROWS-UP/taxi-navi-places/releases/latest/download`（アプリの初期値）。

- `manifest.json` … 都道府県ごとの件数・大きさ・sha256・Overture の版
- `JP-01.db.gz` 〜 `JP-47.db.gz` … 1都道府県につき1ファイル（お店の place 表と、信号・交差点名の signal 表）

## 作り方
GitHub Actions（`.github/workflows/build.yml`）が毎月4日に47都道府県すべてを作り（信号は公開の Overpass から。取れなければ前の版の物を使う）、Releases に置く（古い版は3つまで）。
手で動かすときは Actions の「お店のデータの作成」→「Run workflow」。都道府県だけ作り直すこともできる（例：`群馬県,埼玉県`、`関東`）。

```
pip install -r requirements.txt
python build_places.py --prefs 群馬県,埼玉県 --out ./out
```

- 信頼度 0.6 以上・名前のある物だけ。都道府県の形（Overture の division_area）で切り出す
- 読みは Janome（IPADIC）。アプリは Kuromoji（同じ IPADIC）。旧字体は両方で今の字に直す

## データの出典とライセンス
- Overture Maps Foundation（places）：CDLA Permissive 2.0（Foursquare 由来の物は Apache 2.0）
- OpenStreetMap contributors（信号・交差点名）：ODbL 1.0。© OpenStreetMap contributors
- このリポジトリのデータは上の条件のまま配る。出典を表示して使うこと
