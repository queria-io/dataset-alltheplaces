{# スパイダーごとの日本の施設の数と、取れた実行。1 行がスパイダー 1 つ。
   is_carried_over は、今回の実行で取れず、place が前に取れた実行の行を使い続けているスパイダー。 #}

with latest as (
    select max(run_date) as run_date from {{ ref('place') }}
)

select
    p.spider,
    count(*) as place_count,
    count(*) filter (where not p.is_unattended) as store_count,
    max(p.run_id) as run_id,
    max(p.run_date) as run_date,
    max(p.run_date) < (select run_date from latest) as is_carried_over
from {{ ref('place') }} as p
group by p.spider
order by p.spider
