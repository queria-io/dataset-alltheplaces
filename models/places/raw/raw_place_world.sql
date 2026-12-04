{{ config(materialized='ephemeral') }}

select * from read_json(
    'data/places/place_world.ndjson.gz',
    format = 'newline_delimited',
    columns = {
        'id': 'VARCHAR',
        'spider': 'VARCHAR',
        'lon': 'DOUBLE',
        'lat': 'DOUBLE',
        'properties': 'JSON',
        'run_id': 'VARCHAR',
        'source_url': 'VARCHAR'
    }
)
