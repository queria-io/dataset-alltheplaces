{{ config(materialized='ephemeral') }}

-- raw_place を mart から読むための stg。lat・lon は公開する名前に付け替え、ほかの列は raw のまま
SELECT * RENAME (lat AS latitude, lon AS longitude) FROM {{ ref('raw_place') }}
