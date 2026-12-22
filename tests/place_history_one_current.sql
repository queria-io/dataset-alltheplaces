-- 1 つの施設の今の状態（valid_to が NULL）は 1 行まで。期間は前後に重ならない
SELECT place_id
FROM {{ ref('place_history') }}
GROUP BY place_id
HAVING count(*) FILTER (WHERE valid_to IS NULL) > 1
UNION ALL
SELECT place_id
FROM (
    SELECT place_id, valid_to, lead(valid_from) OVER (PARTITION BY place_id ORDER BY valid_from) AS next_from
    FROM {{ ref('place_history') }}
)
WHERE next_from IS NOT NULL AND (valid_to IS NULL OR next_from < valid_to)
UNION ALL
SELECT place_id FROM {{ ref('place_history') }} WHERE valid_to <= valid_from
