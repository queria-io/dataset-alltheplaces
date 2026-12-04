-- 日本向けの抽出条件が世界表に掛かると、国外の座標が消える。
select count(*) as places_outside_japan
from {{ ref('place_world') }}
where country <> 'JP'
    and geometry is not null
having count(*) = 0
