import json
import tempfile
import unittest
import zipfile
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import duckdb
from jinja2 import Environment

from pipelines import alltheplaces


PLACES_MODELS = Path(__file__).resolve().parents[1] / "models/places"
RUN = {
    "run_id": "2026-11-28-13-32-35",
    "output_url": "https://data.example.com/runs/2026-11-28-13-32-35/output.zip",
    "insights_url": "https://data.example.com/insights.json",
}


def feature(place_id, country, coords, **extra):
    properties = {"name": place_id, "amenity": "restaurant", "@source_uri": "removed"}
    if country is not None:
        properties["addr:country"] = country
    return {
        "id": place_id,
        "geometry": None if coords is None else {"type": "Point", "coordinates": coords},
        "properties": properties | extra,
    }


class TestLatestRun(unittest.TestCase):
    def test_a_run_that_finished_late_does_not_replace_a_newer_one(self):
        runs = [
            {"run_id": "2026-12-19-13-33-01", "output_url": "https://data.example.com/b.zip", "spiders": 2},
            {"run_id": "2026-12-12-13-32-53", "output_url": "https://data.example.com/a.zip", "spiders": 2},
            {"run_id": "2026-12-26-13-33-00"},
        ]
        with patch.object(alltheplaces, "_open", return_value=json.dumps(runs).encode()):
            self.assertEqual(alltheplaces.latest_run()["run_id"], "2026-12-19-13-33-01")


class TestPlaces(unittest.TestCase):
    def test_extract_both_tables_from_one_archive(self):
        data = {
            "chain_jp": [
                feature("domestic", None, [139.7, 35.6]),
                feature("duplicate", "JP", [139.8, 35.6], name="first"),
                feature("duplicate", "JP", [139.9, 35.7], name="second"),
                feature("foreign", "TW", [121.5, 25.0]),
                feature("wrong_point", "JP", [121.5, 25.0]),
            ],
            "chain_global": [
                feature("japan", "JP", [139.7, 35.6]),
                feature("france", " fr ", [2.3, 48.8]),
                feature("no_point", "FR", None, end_date="yes"),
                feature("unknown", "unknown", [181.0, 45.0]),
            ],
            "other": [
                feature("not_selected_in_japan", "JP", [139.7, 35.6]),
                {"id": "address_only", "properties": {"addr:country": "FI", "addr:full": "1 Example St"}},
            ],
        }
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            with zipfile.ZipFile("fixture.zip", "w") as archive:
                for spider, features in data.items():
                    archive.writestr(f"output/{spider}.geojson", json.dumps({"features": features}))
                partially_valid = json.dumps(feature("bad_tail", "JP", [139.7, 35.6]))
                archive.writestr("output/truncated_jp.geojson", '{"features": [' + partially_valid + ',')

            def copy_fixture(_url, path, **_options):
                contents = Path("fixture.zip").read_bytes()
                path.write_bytes(contents)
                return len(contents)

            with (
                patch.object(alltheplaces, "download", side_effect=copy_fixture) as download,
                patch.object(alltheplaces, "japan_spiders", return_value={"chain_global"}),
            ):
                alltheplaces.download_places(RUN)
            self.assertEqual(download.call_count, 1)
            self.assertEqual(
                sorted(path.name for path in Path("data/places").iterdir()),
                ["place.ndjson", "place_world.ndjson.gz"],
            )

            japan = [json.loads(line) for line in Path("data/places/place.ndjson").read_text().splitlines()]
            self.assertCountEqual([row["id"] for row in japan], ["domestic", "duplicate", "japan"])
            self.assertTrue(all("@source_uri" not in row["properties"] for row in japan))

            with duckdb.connect() as connection:
                connection.execute("INSTALL spatial; LOAD spatial")
                jinja = Environment()
                for layer, model in (
                    ("raw", "raw_place_world"),
                    ("stg", "stg_place_world"),
                    ("mart", "world_places"),
                ):
                    template = jinja.from_string((PLACES_MODELS / layer / f"{model}.sql").read_text())
                    sql = template.render(
                        config=lambda **_options: "", ref=lambda name: name, load_relation=lambda _table: None, this=None
                    )
                    connection.execute(f"CREATE VIEW {model} AS {sql}")
                world = connection.execute(
                    "SELECT place_id, country, name, st_astext(geometry), run_date, source_url, end_date FROM world_places"
                ).fetchall()
            by_id = {row[0]: row[1:] for row in world}
            self.assertEqual(len(world), 9)
            self.assertEqual(by_id["chain_jp/duplicate"][1], "first")
            self.assertEqual(by_id["chain_global/france"][:3], ("FR", "france", "POINT (2.3 48.8)"))
            self.assertEqual(by_id["chain_global/no_point"][2], None)
            self.assertEqual(by_id["chain_global/no_point"][5], "yes")
            self.assertEqual(by_id["chain_global/unknown"][0], None)
            self.assertIn("other/not_selected_in_japan", by_id)
            self.assertTrue(all(row[4].isoformat() == "2026-11-28" and row[5] == RUN["output_url"] for row in world))


class TestCarriedSpiders(unittest.TestCase):
    def test_world_places_keeps_the_published_rows_of_spiders_the_run_lost(self):
        macro = Environment().from_string((PLACES_MODELS.parents[1] / "macros/carried_spiders.sql").read_text())
        model = Environment().from_string((PLACES_MODELS / "mart/world_places.sql").read_text())
        sql = model.render(
            ref=lambda name: name,
            this="published",
            load_relation=lambda table: table,
            carried_spiders=macro.module.carried_spiders,
        )
        with duckdb.connect() as connection:
            for table, run, counts in (
                ("published", "2026-12-12", {"lost": 40, "halved": 40, "smaller": 40, "few": 19}),
                ("stg_place_world", "2026-12-19", {"halved": 19, "smaller": 20, "new": 1}),
            ):
                rows = ", ".join(f"('{spider}', {n})" for spider, n in counts.items())
                connection.execute(
                    f"create table {table} as select spider || '/' || i as place_id, spider, date '{run}' as run_date"
                    f" from (values {rows}) as s (spider, n), unnest(range(n)) as r (i)"
                )
            connection.execute(
                "insert into published select 'old/' || i, 'old', date '2026-10-01' from range(40) as r (i)"
            )
            counted = connection.execute(
                f"select spider, count(*), min(run_date)::varchar from ({sql}) group by spider order by spider"
            ).fetchall()
        self.assertEqual(
            counted,
            [
                ("halved", 40, "2026-12-12"),
                ("lost", 40, "2026-12-12"),
                ("new", 1, "2026-12-19"),
                ("smaller", 20, "2026-12-19"),
            ],
        )
