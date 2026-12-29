---
$schema: https://fdl.queria.io/schemas/table/v1.json
table: places.place_history
title:
  ja: 日本の施設の履歴
  en: History of facilities in Japan
description:
  ja: |-
    1 行が、1 つの施設がある期間 AllThePlaces の実行にあったときの状態です。`valid_from` から `valid_to` の前まで、この状態で載っていました。`valid_to` が NULL の行が今の状態です。チェーンの出店・撤退の時期を調べるときは、`place_id` ではなく `facility_id` で数えてください。

    - `place_id` は施設が同じでも変わることがあります。マクドナルドは実行のたびに全店の ID が変わります。`facility_id` は、ある ID が消えてから 8 週以内に同じスパイダーの別の ID が同じ位置に現れたとき、同じ施設としてつないだものです
    - 位置も ID も一度に変わった施設はつながらず、撤退と出店に見えます。1 つのスパイダーで同じ日に多くの施設が消えたときは、配布元の ID や座標の付け方の変化か、取得の失敗を疑ってください（日本郵便やヤマト運輸の 2026 年など）
    - 時刻は AllThePlaces の実行の開始時刻です。施設が実行に初めて現れた時刻・消えた時刻で、実際の開店・閉店の日とは違います

    そのほかの注意は、このテーブルのガイドにあります。
  en: |-
    Each row is the state of one facility while it was in AllThePlaces runs for a period. It was listed in this state from `valid_from` until just before `valid_to`. Rows where `valid_to` is NULL are the current state. To see when chains opened or closed locations, count by `facility_id`, not `place_id`.

    - `place_id` can change for the same facility. McDonald's IDs change for every store on every run. `facility_id` links IDs of the same spider when a new ID appears at the same location within 8 weeks after another one disappeared
    - Facilities whose ID and location changed at once are not linked and look like a closure and an opening. When many facilities of one spider disappear on the same day, suspect a change in the source's IDs or coordinates, or a failed crawl (for example Japan Post and Yamato in 2026)
    - Times are the start times of AllThePlaces runs: when a facility first appeared in or disappeared from a run. They differ from the actual opening and closing dates

    Other notes are in the guide for this table.
topics:
  - POI
  - 施設
  - 店舗
  - チェーン店
  - 履歴
primary_key: [facility_id, valid_from]
sources:
  - alltheplaces
spatial_coverage: [JP]
columns:
  - name: facility_id
    title:
      ja: つないだ施設の ID
      en: Connected facility ID
    description:
      ja: 同じ施設とみなした place_id のうち最初のもの。出店・撤退や施設の数はこの列で数える
      en: The first of the place_id values regarded as the same facility. Count openings, closures, and facilities using this column
  - name: place_id
    title:
      ja: 施設 ID
      en: Facility ID
    description:
      ja: places.place の place_id。同じ施設でも実行ごとに変わることがある
      en: place_id of places.place. May change from run to run even for the same facility
  - name: valid_from
    title:
      ja: 載り始めた時刻
      en: Time first listed
    description:
      ja: この状態で実行に現れた AllThePlaces の実行の開始時刻
      en: Start time of the AllThePlaces run in which it appeared in this state
  - name: valid_to
    title:
      ja: 終わった時刻
      en: End time of day
    description:
      ja: 状態が変わったか実行から消えた AllThePlaces の実行の開始時刻。今の状態は NULL
      en: Start time of the AllThePlaces run in which the state changed or the item disappeared. NULL for the current state
  - name: spider
    title:
      ja: スパイダー名
      en: Spider name
  - name: name
    title:
      ja: 名称
      en: Name
  - name: brand_name
    title:
      ja: ブランド
      en: Brand
  - name: branch
    title:
      ja: 店舗名
      en: Store name
  - name: latitude
    title:
      ja: 緯度
      en: Latitude
    description:
      ja: 小数 6 桁に丸めた値
      en: Value rounded to 6 decimal places
  - name: longitude
    title:
      ja: 経度
      en: Longitude
    description:
      ja: 小数 6 桁に丸めた値
      en: Value rounded to 6 decimal places
---
# 日本の施設の履歴

1 行が、1 つの施設がある期間 AllThePlaces の実行にあったときの状態です。`valid_from` から `valid_to` の前まで、この状態で載っていました。`valid_to` が NULL の行が今の状態です。チェーンの出店・撤退の時期を調べるときは、`place_id` ではなく `facility_id` で数えてください。

- `place_id` は施設が同じでも変わることがあります。マクドナルドは実行のたびに全店の ID が変わります。`facility_id` は、ある ID が消えてから 8 週以内に同じスパイダーの別の ID が同じ位置に現れたとき、同じ施設としてつないだものです
- 位置も ID も一度に変わった施設はつながらず、撤退と出店に見えます。1 つのスパイダーで同じ日に多くの施設が消えたときは、配布元の ID や座標の付け方の変化か、取得の失敗を疑ってください（日本郵便やヤマト運輸の 2026 年など）
- 時刻は AllThePlaces の実行の開始時刻です。施設が実行に初めて現れた時刻・消えた時刻で、実際の開店・閉店の日とは違います
- 名称・ブランド・店舗名・位置のどれかが変わると、前の行を閉じて新しい行を足します
- ある時刻にあった施設は `valid_from <= 時刻 and (valid_to is null or valid_to > 時刻)` で絞れます
- スパイダーが取得できなかった週は、そのスパイダーの施設を閉じません（`places.place` と同じく最大 8 週）
- 2024 年までは月の最初の実行だけ、2025 年からは毎週の実行を読んでいます。最初の行は 2018 年ですが、日本のスパイダーは 2025 年までは十数本で、多くのチェーンは 2026 年から始まります
- 国をまたぐスパイダー（ユニクロなど）の日本の施設は、AllThePlaces が国別の集計を出している実行からです
