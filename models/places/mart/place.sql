{# raw_place のタグを平坦化した日本の施設。列の選び方は place.tabledoc.yml。
   スパイダーが相手のサイトの変更やアクセスの拒否で一時的に取れなくなった週に、そのチェーンの施設が表から消えないよう、
   今回の件数が公開中の表の半分に満たないスパイダー（公開中に 20 件以上あるもの）は、公開中の表の行をそのまま使う。
   使い続けるのは、そのスパイダーが最後に取れた実行から 8 週まで。行の run_id・run_date は取れた実行のまま残るので、
   古い行は run_date で見分けられる（スパイダーごとの状態は spiders） #}

{%- set published = load_relation(this) %}

with tagged as (
    select
        *,
        -- OpenStreetMap で施設の種類を表す主なキー。先に見つかったものを種類とする
        case
            when properties->>'shop' is not null then 'shop'
            when properties->>'amenity' is not null then 'amenity'
            when properties->>'leisure' is not null then 'leisure'
            when properties->>'tourism' is not null then 'tourism'
            when properties->>'office' is not null then 'office'
            when properties->>'healthcare' is not null then 'healthcare'
            when properties->>'craft' is not null then 'craft'
            when properties->>'emergency' is not null then 'emergency'
        end as category_key,
        -- addr:state に都道府県を入れるスパイダーもある。番号を入れるもの（nissan）は使わない
        coalesce(
            properties->>'addr:province',
            case
                when regexp_matches(properties->>'addr:state', '[都道府県]$')
                    then properties->>'addr:state'
            end
        ) as province
    from {{ ref('stg_place') }}
),

current_run as (
select
    spider || '/' || id as place_id,
    spider,
    coalesce(properties->>'brand:ja', properties->>'brand') as brand_name,
    properties->>'brand:en' as brand_name_en,
    properties->>'brand:wikidata' as brand_wikidata,
    coalesce(properties->>'name:ja', properties->>'name') as name,
    coalesce(properties->>'branch:ja', properties->>'branch') as branch,
    properties->>'ref' as ref,
    category_key,
    properties->>category_key as category,
    -- 無人の設備。店舗として数えるときは除く
    coalesce(category_key || '=' || (properties->>category_key) in (
        'amenity=vending_machine',
        'amenity=post_box',
        'amenity=atm',
        'amenity=telephone',
        'emergency=defibrillator',
        'amenity=bicycle_rental',
        'amenity=bicycle_parking',
        'amenity=parking',
        'amenity=photo_booth',
        'amenity=parcel_locker',
        'amenity=luggage_locker',
        'amenity=charging_station'
    ), false) as is_unattended,
    coalesce(
        properties->>'addr:full',
        nullif(concat_ws(' ',
            province,
            properties->>'addr:city',
            properties->>'addr:street_address'
        ), '')
    ) as full_address,
    properties->>'addr:postcode' as postal_code,
    province as prefecture,
    properties->>'addr:city' as city_and_county,
    properties->>'phone' as phone,
    properties->>'website' as website,
    properties->>'opening_hours' as opening_hours,
    coalesce(properties->>'operator:ja', properties->>'operator') as operator,
    latitude,
    longitude,
    st_point(longitude, latitude) as geometry,
    run_id,
    cast(strptime(left(run_id, 10), '%Y-%m-%d') as date) as run_date
from tagged
)

{%- if published %}
,

current_count as (
    select spider, count(*) as n from current_run group by spider
),

published_count as (
    select spider, count(*) as n, max(run_date) as last_run_date from {{ published }} group by spider
),

-- 今回の取得が欠けたスパイダー
carried as (
    select p.spider
    from published_count as p
    left join current_count as c using (spider)
    where p.n >= 20
        and coalesce(c.n, 0) < 0.5 * p.n
        and p.last_run_date >= (select max(run_date) from current_run) - interval 56 day
)

select * from current_run
where spider not in (select spider from carried)
union all by name
select * from {{ published }}
where spider in (select spider from carried)
{%- else %}

select * from current_run
{%- endif %}
