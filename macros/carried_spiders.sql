{# 今回の実行（current）で取得が欠けたスパイダーの一覧。place と world_places が、公開中の表（published）の行を残すために使う。
   欠けたとみなすのは、今回の件数が公開中の表の半分に満たないスパイダー（公開中に 20 件以上あるもの）。
   残すのは、そのスパイダーが最後に取れた実行から 8 週まで #}
{% macro carried_spiders(published, current) -%}
select p.spider
from (select spider, count(*) as n, max(run_date) as last_run_date from {{ published }} group by spider) as p
left join (select spider, count(*) as n from {{ current }} group by spider) as c using (spider)
where p.n >= 20
    and coalesce(c.n, 0) < 0.5 * p.n
    and p.last_run_date >= (select max(run_date) from {{ current }}) - interval 56 day
{%- endmacro %}
