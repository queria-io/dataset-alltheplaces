-- つないだ施設が同じ時刻に 2 つの状態を持たない
select facility_id
from (
    select facility_id, valid_from, max(coalesce(valid_to, timestamptz '9999-01-01')) over (
        partition by facility_id order by valid_from rows between unbounded preceding and 1 preceding
    ) as previous_to
    from {{ ref('place_history') }}
)
where previous_to > valid_from
