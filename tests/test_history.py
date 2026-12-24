import importlib.util
import os
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import duckdb
from dbt.adapters.duckdb.environments.local import DuckDBCursorWrapper

from pipelines import history

MODELS = Path(__file__).resolve().parents[1] / "models/places"
EARLIER = "timestamptz '2026-12-05 13:32:33+00'"


def load(path: str):
    spec = importlib.util.spec_from_file_location(path, MODELS / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Dbt:
    """dbt の Python モデルに渡す dbt の代わり。ref は名前に対応する表を返す"""

    def __init__(self, con, tables: dict[str, str]):
        self.con, self.tables = con, tables

    def config(self, **_):
        pass

    def ref(self, name):
        return self.con.table(self.tables[name])


def connect():
    con = duckdb.connect()
    con.execute(f"create table stg_place_history ({history.COLUMNS})")
    con.execute(
        f"""insert into stg_place_history values
        ('a/1', {EARLIER}, null, 'a', 'X', 'B', '1', 35.0, 139.0),
        ('a/2', {EARLIER}, null, 'a', 'Y', 'B', '2', 35.0, 139.0),
        ('a/4', {EARLIER}, null, 'a', 'W', 'B', '4', 35.0, 139.0)"""
    )
    # place と同じ型（位置は DOUBLE）
    con.execute(
        """create table place as select * from (values
        ('a/1', 'a', 'X', 'B', '1', 35.0::double, 139.0::double, '2026-12-19-13-33-01'),
        ('a/3', 'a', 'Z', 'B', '3', 35.1::double, 139.1::double, '2026-12-19-13-33-01'),
        ('a/4', 'a', 'W2', 'B', '4', 35.0::double, 139.0::double, '2026-12-19-13-33-01')
        ) as t(place_id, spider, name, brand_name, branch, latitude, longitude, run_id)"""
    )
    return con


class PlaceHistoryModelTest(unittest.TestCase):
    def test_steps_previous_history_with_place(self):
        con = connect()
        model = load("mart/place_history.py")
        # dbt が渡す session と同じもの。session.execute からは、モデルの中の変数が見えない
        session = DuckDBCursorWrapper(con)
        rows = model.model(Dbt(con, {"stg_place_history": "stg_place_history", "place": "place"}), session)
        got = {(r[1], r[5], r[3] is None) for r in rows.fetchall()}
        self.assertEqual(
            got,
            {
                ("a/1", "X", True),  # 変わらない施設は開いたまま
                ("a/2", "Y", False),  # 消えた施設は閉じる
                ("a/3", "Z", True),  # 新しい施設は開く
                ("a/4", "W", False),  # 名称が変わった施設は前の行を閉じ
                ("a/4", "W2", True),  # 新しい行を開く
            },
        )

    def test_kept_spiders_are_not_closed(self):
        con = connect()
        con.execute(f"create table current as {history.current_sql('place')}")
        sql = history.step_sql("stg_place_history", "current", "now()", ["a"])
        closed = con.execute(f"select place_id from ({sql}) where valid_to is not null").fetchall()
        self.assertEqual(sorted(closed), [("a/4",)])


class StgPlaceHistoryModelTest(unittest.TestCase):
    def test_empty_when_disabled(self):
        con = duckdb.connect()
        model = load("stg/stg_place_history.py")
        with patch.dict(os.environ, {"ATP_HISTORY": "0"}):
            rows = model.model(Dbt(con, {}), con).fetchall()
        self.assertEqual(rows, [])

    def test_reads_the_published_history_without_facility_id(self):
        con = duckdb.connect()
        con.execute("attach ':memory:' as alltheplaces; create schema alltheplaces.places")
        con.execute(f"create table alltheplaces.places.place_history (facility_id varchar, {history.COLUMNS})")
        with patch.dict(os.environ, {"ATP_HISTORY": "1"}):
            rows = load("stg/stg_place_history.py").model(Dbt(con, {}), con)
        self.assertEqual(rows.columns, [c.split()[0] for c in history.COLUMNS.split(", ")])

    def test_rebuilds_when_not_published(self):
        con = duckdb.connect()
        model = load("stg/stg_place_history.py")

        def rebuild(session):
            session.execute(f"create or replace temp table place_history ({history.COLUMNS})")
            session.execute(
                f"insert into temp.place_history values ('a/1', {EARLIER}, null, 'a', 'X', 'B', '1', 35.0, 139.0)"
            )

        with patch.dict(os.environ, {"ATP_HISTORY": "1"}), patch.object(history, "rebuild", rebuild):
            rows = model.model(Dbt(con, {}), con).fetchall()
        self.assertEqual([r[0] for r in rows], ["a/1"])


class RunTimeTest(unittest.TestCase):
    def test_run_time(self):
        self.assertEqual(history.run_time("2026-12-19-13-33-01").isoformat(), "2026-12-19T13:33:01+00:00")


class LinkFacilitiesTest(unittest.TestCase):
    @staticmethod
    def stay(place_id, start, end, branch="x", latitude=35.0):
        day = [None if d is None else datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=d) for d in (start, end)]
        return ("a", latitude, 139.0, *day, place_id, branch)

    def test_links_ids_reissued_at_the_same_place(self):
        links = history.link_facilities([self.stay("1", 0, 7), self.stay("2", 7, 14), self.stay("3", 21, None)])
        self.assertEqual(links, {"2": "1", "3": "1"})

    def test_does_not_link_other_places_long_gaps_or_overlaps(self):
        stay = self.stay
        self.assertEqual(history.link_facilities([stay("1", 0, 7), stay("2", 7, None, latitude=35.1)]), {})
        self.assertEqual(history.link_facilities([stay("1", 0, 7), stay("2", 7 + history.CARRY_DAYS + 1, None)]), {})
        self.assertEqual(history.link_facilities([stay("1", 0, 8), stay("2", 7, None)]), {})

    def test_prefers_the_same_branch(self):
        stay = self.stay
        links = history.link_facilities(
            [stay("1", 0, 7, "p"), stay("2", 0, 7, "q"), stay("3", 7, None, "q"), stay("4", 7, None, "p")]
        )
        self.assertEqual(links, {"3": "2", "4": "1"})

    def test_returned_id_is_not_linked_to_one_listed_at_the_same_time(self):
        stays = [self.stay("1", 0, 7), self.stay("2", 7, None), self.stay("1", 14, None)]
        self.assertEqual(history.link_facilities(stays), {})


class SameRunTest(unittest.TestCase):
    def test_adding_the_same_run_again_replaces_it(self):
        """遡りの最後の実行と place の実行が同じでも、長さ 0 の行や重なる期間を作らない"""
        con = connect()
        at = "timestamptz '2026-12-19 13:33:01+00'"
        con.execute(f"create table current as {history.current_sql('place')}")
        con.execute(f"create table once as {history.step_sql('stg_place_history', 'current', at)}")
        # 同じ時刻に、少し違う状態（a/3 が無い）をもう一度足す
        con.execute("create table current2 as select * from current where place_id <> 'a/3'")
        rows = con.execute(f"select * from ({history.step_sql('once', 'current2', at)})").fetchall()
        self.assertFalse([r for r in rows if r[2] is not None and r[2] <= r[1]])
        self.assertEqual(sorted(r[0] for r in rows if r[2] is None), ["a/1", "a/4"])
        self.assertNotIn("a/3", {r[0] for r in rows})
        # 同じ状態をもう一度足しても変わらない
        again = con.execute(f"select * from ({history.step_sql('once', 'current', at)})").fetchall()
        self.assertCountEqual(again, con.execute("select * from once").fetchall())
