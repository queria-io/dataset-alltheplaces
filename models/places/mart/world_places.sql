{# 世界の施設。取得が欠けたスパイダーは、place と同じく、前に取れた実行の行を公開中の表から残す（macros/carried_spiders.sql）。
   配布元の実行が途中で打ち切られると、多くのスパイダーのファイルが書きかけになり、まとめて欠ける。
   行の run_id・run_date・source_url は取れた実行のまま残る #}

{%- set published = load_relation(this) %}
{%- if published %}

with carried as materialized (
    {{ carried_spiders(published, ref('stg_place_world')) }}
)

select * from {{ ref('stg_place_world') }}
where spider not in (select spider from carried)
union all by name
select * from {{ published }}
where spider in (select spider from carried)
{%- else %}

select * from {{ ref('stg_place_world') }}
{%- endif %}
