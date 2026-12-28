# AllThePlaces の施設

チェーン店・郵便局・ATM・自動販売機など、世界の施設を SQL で集計・地図表示できるデータセットです。日本の施設を使う分析には、国内向けの `places.place` を利用できます。

## 出典と利用条件

[AllThePlaces](https://www.alltheplaces.xyz/) が毎週公開する施設データを加工しています。AllThePlaces は、各社の公式サイトの店舗検索をスパイダーで読み、取得結果をまとめて配布しています。

- データは [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) で提供されています。スパイダーのソースコードは [MIT ライセンス](https://github.com/alltheplaces/alltheplaces/blob/master/LICENSE)です
- Queria は、タグを列に変換し、世界表と日本向けのテーブルを作成しています

日本向けのテーブルには、次の施設を取り出しています。

- 日本向けのスパイダー（名前が `_jp` で終わるもの）の全件
- 複数の国を回るスパイダー（ユニクロ、サイゼリヤ、ツルハドラッグなど）のうち、国コードが JP の施設

## テーブル

| テーブル | 内容 |
| --- | --- |
| `places.place` | 1 行が 1 施設。ブランド（名前と Wikidata ID）、店舗名、店舗番号、施設の種類、住所、電話番号、営業時間、位置 |
| `places.place_history` | 日本の施設が AllThePlaces の実行にあった期間と、その間の名称・ブランド・店舗名・位置。1 行が 1 施設の 1 期間。チェーンの出店・撤退は、ID の振り直しをつないだ `facility_id` で数える |
| `places.world_places` | 配布ファイルに収録された世界の施設。国・地域コード、名称、ブランド、住所、営業時間、閉店情報、座標、配布ファイルの URL と実行 ID を持つ |

## 使い方

無人の設備を除いて、施設の種類ごとに数える:

```sql
SELECT category_key, category, count(*) AS places
FROM alltheplaces.places.place
WHERE NOT is_unattended
GROUP BY ALL
ORDER BY places DESC
LIMIT 10;
```

世界表から、フランスの座標付きの飲食店を取得する:

```sql
SELECT place_id, name, locality, latitude, longitude, run_id, source_url
FROM alltheplaces.places.world_places
WHERE country = 'FR'
  AND category_key = 'amenity'
  AND category = 'restaurant'
  AND geometry IS NOT NULL
LIMIT 20;
```

世界表は、名称、ブランド、運営者、施設の種類のいずれかがある行を収録します。住所だけの行は含めません。同じスパイダーが同じ ID を複数回出したときは先頭の1件を残します。同じ施設を異なるスパイダーが収録した場合は、別の行として残ります。配布元に有効な点座標がない施設は緯度・経度・位置が NULL です。国・地域コードは配布元の `addr:country` を使い、英字2文字の形式に合わない値は NULL にします。配布元による推定を含む場合があります。各項目の意味は [AllThePlaces のデータ形式](https://github.com/alltheplaces/alltheplaces/blob/master/DATA_FORMAT.md)をご覧ください。

## 日本向けテーブルの収録範囲

- 自動販売機・郵便ポスト・ATM・公衆電話・AED・シェアサイクルのポート・駐輪場・駐車場・証明写真機・宅配ロッカー・コインロッカー・充電スタンドは `is_unattended` が true で、全体の約 7 割（約 60 万件）を占めます。店舗として数えるときは `WHERE NOT is_unattended` で除いてください
- 残る約 24 万件の上位は、コンビニ（shop=convenience、約 5.7 万）、郵便局（約 2.9 万）、薬局（約 2.2 万）、ファストフード（約 1.9 万）、ガソリンスタンド（約 1.8 万）、ドラッグストア（shop=chemist、約 1.2 万）です
- 個人店はほとんど収録されていません。調剤薬局のように、チェーンの店舗検索に系列外の店舗が載っている場合だけ入ります
- 同じ店舗が複数のスパイダーから入ることがあり（コンビニとその中の銀行 ATM など）、その場合は別の行になります
- 施設の種類は OpenStreetMap のタグのキー（`category_key`: shop / amenity / leisure / tourism / office / healthcare / craft / emergency）と値（`category`）です。どのキーも無い施設は NULL です
- `place_id` は実行をまたいでも同じ施設に同じ値が付くことが多いですが、保証はありません
- 住所の表記はスパイダーごとに統一されていません。都道府県・市区町村の列は入っていないスパイダーが多くあります

取り込みでは次のものを除いています。

- 国コードが JP 以外の施設（日本向けのスパイダーに混ざる国外の店舗、数十件）
- 位置が点でない施設（座標の無いものなど、約 1,200 件）
- 座標が日本の外接矩形から外れる施設（数十件）
- 同じスパイダーが同じ ID で 2 回出した施設の 2 件目（数件）
- 取得元の API の URL（@source_uri タグ）。サイトに埋め込まれた API キーを含むことがあるため

## ビルド

```bash
git clone https://github.com/queria-io/dataset-shared.git shared  # 初回のみ。更新は git -C shared pull
uv sync
bash scripts/build.sh
```

`main.py` が AllThePlaces の[実行の一覧](https://data.alltheplaces.xyz/runs/history.json)から、開始が最も新しい実行を選び、配布 ZIP を一度取得して、GeoJSON を1地点ずつ読みます。途中で壊れているファイルはスパイダー単位で除きます。件数が公開中の表の半分に満たないスパイダー（公開中に 20 件以上あるもの）は、取得が欠けたとみなし、`places.place`・`places.world_places` とも公開中の表の行を最大 8 週残します。日本向けの抽出条件に使うスパイダー名は、配布元の実行統計（`stats/_insights.json`）から取得します。世界表の中間ファイルは gzip で圧縮し、配布 ZIP は抽出が終わった時点で削除します。そのあと dbt build で各テーブルを作り直します。必要なディスク容量には、抽出時の配布 ZIP と中間ファイル、およびビルド時のテーブル出力が含まれます。

AllThePlaces は毎週土曜に実行を始め、配布物がそろうのは水曜ごろです。Sync は毎週金曜 04:00（JST）に取得し直します。

抽出処理と世界表の SQL は、少量のテスト用 ZIP を使って確認できます。

```bash
uv run python -m unittest discover -s tests -p 'test_*.py'
```

## ライセンス

このリポジトリのコードのライセンスは [MIT](LICENSE.md) です。データには適用されません。データの利用条件は、出典の説明を確認してください。
