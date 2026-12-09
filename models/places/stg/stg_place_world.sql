{{ config(materialized='ephemeral') }}

with tagged as (
    select
        *,
        case
            when properties->>'shop' is not null then 'shop'
            when properties->>'amenity' is not null then 'amenity'
            when properties->>'leisure' is not null then 'leisure'
            when properties->>'tourism' is not null then 'tourism'
            when properties->>'office' is not null then 'office'
            when properties->>'healthcare' is not null then 'healthcare'
            when properties->>'craft' is not null then 'craft'
            when properties->>'emergency' is not null then 'emergency'
            when properties->>'man_made' is not null then 'man_made'
            when properties->>'public_transport' is not null then 'public_transport'
            when properties->>'railway' is not null then 'railway'
        end as category_key,
        upper(trim(properties->>'addr:country')) as source_country,
        coalesce(properties->>'addr:state', properties->>'addr:province') as region
    from {{ ref('raw_place_world') }}
)

select
    spider || '/' || id as place_id,
    spider,
    case when regexp_full_match(source_country, '[A-Z]{2}') then source_country end as country,
    properties->>'name' as name,
    properties->>'brand' as brand_name,
    properties->>'brand:wikidata' as brand_wikidata,
    properties->>'branch' as branch,
    properties->>'ref' as ref,
    category_key,
    properties->>category_key as category,
    coalesce(
        properties->>'addr:full',
        nullif(concat_ws(' ',
            properties->>'addr:street_address',
            properties->>'addr:city',
            region,
            properties->>'addr:postcode'
        ), '')
    ) as full_address,
    region,
    properties->>'addr:city' as locality,
    properties->>'addr:postcode' as postal_code,
    properties->>'phone' as phone,
    properties->>'website' as website,
    properties->>'opening_hours' as opening_hours,
    properties->>'end_date' as end_date,
    properties->>'operator' as operator,
    lat as latitude,
    lon as longitude,
    st_point(lon, lat) as geometry,
    run_id,
    cast(strptime(left(run_id, 10), '%Y-%m-%d') as date) as run_date,
    source_url
from tagged
