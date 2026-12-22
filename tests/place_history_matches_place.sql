-- place の施設は、どれも今の状態の行を place_history に 1 つ持つ
SELECT p.place_id
FROM {{ ref('place') }} AS p
ANTI JOIN (SELECT place_id FROM {{ ref('place_history') }} WHERE valid_to IS NULL) AS h USING (place_id)
