"""施設の状態の履歴（places.place_history）を作るための関数。

1 行が 1 施設のある期間の状態で、valid_from から valid_to の前まで、その状態で AllThePlaces の実行にあった。
valid_to が NULL の行が今の状態。状態は STATE の列で、どれかが変わるか実行から消えると、その行を閉じて新しい行を足す。
時刻は AllThePlaces の実行の開始時刻。dbt の Python モデル（models/places/stg/stg_place_history.py と
models/places/mart/place_history.py）が使う。
"""

import io
import json
import logging
import tarfile
import tempfile
import time
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import ijson

from pipelines.alltheplaces import (
    JAPAN_BBOX,
    REQUEST_TIMEOUT,
    USER_AGENT,
    _open,
    _point,
    japan_spiders,
)
from shared.fetch import RangeFile, RangeNotSupported

logger = logging.getLogger("pipelines")

HISTORY_URL = "https://data.alltheplaces.xyz/runs/history.json"
STATE = ("spider", "name", "brand_name", "branch", "latitude", "longitude")
COLUMNS = (
    "place_id varchar, valid_from timestamptz, valid_to timestamptz, spider varchar, name varchar,"
    " brand_name varchar, branch varchar, latitude double, longitude double"
)
SNAPSHOT_COLUMNS = (
    "{'place_id': 'VARCHAR', 'spider': 'VARCHAR', 'name': 'VARCHAR', 'brand_name': 'VARCHAR',"
    " 'branch': 'VARCHAR', 'latitude': 'DOUBLE', 'longitude': 'DOUBLE'}"
)
READ_TRIES = 4
FOREVER = datetime.max.replace(tzinfo=UTC)
# この日より前の実行は月の最初の 1 回だけ読む。日本のスパイダーがほとんど無く、毎週読む意味が薄い
WEEKLY_FROM = "2025-01-01"
# 件数が前の実行の半分に満たないスパイダーは取れなかったとみなし、閉じずに残す（mart の place と同じ規則）
CARRY_MIN_ROWS = 20
CARRY_DAYS = 56


def run_time(run_id: str) -> datetime:
    return datetime.strptime(run_id, "%Y-%m-%d-%H-%M-%S").replace(tzinfo=UTC)


def current_sql(table: str, where: str = "true") -> str:
    """施設の表から、1 施設 1 行の今の状態を取り出す。位置は 6 桁（約 10cm）に丸め、丸めの揺れを変化に数えない"""
    return f"""
        select
            place_id, spider, name, brand_name, branch,
            round(latitude, 6) as latitude, round(longitude, 6) as longitude
        from {table}
        where {where}
        qualify row_number() over (partition by place_id order by name) = 1
    """


def step_sql(previous: str, current: str, at: str, kept_spiders: list[str] = ()) -> str:
    """前の履歴（previous）に今の状態（current）を足した履歴を返す SQL。at は今の状態の時刻（timestamptz の SQL 式）。
    kept_spiders のスパイダーは今回取れなかったとみなし、今の状態に無い施設を閉じない。
    前の履歴が at 以降の変化を含むとき（同じ実行をもう一度足すとき）は、at の前の状態に戻してから足す"""
    state = lambda t: "hash(" + ", ".join(f"{t}.{c}" for c in STATE) + ")"
    kept = "false" if not kept_spiders else "o.spider in (" + ", ".join(f"'{s}'" for s in kept_spiders) + ")"
    return f"""
        with base as (
            select * replace (case when valid_to >= {at} then null else valid_to end as valid_to)
            from {previous}
            where valid_from < {at}
        ),
        open as (select * from base where valid_to is null),
        same as (
            select o.place_id
            from open as o
            join {current} as c using (place_id)
            where {state('o')} = {state('c')}
        )
        select * from base where valid_to is not null
        union all by name
        select o.* replace (
            case when s.place_id is not null or (c.place_id is null and {kept}) then null else {at} end as valid_to
        )
        from open as o
        left join same as s using (place_id)
        left join {current} as c using (place_id)
        union all by name
        select c.*, {at} as valid_from, null::timestamptz as valid_to
        from {current} as c
        anti join same as s using (place_id)
    """


def runs() -> list[dict]:
    """読む実行。WEEKLY_FROM より前は月の最初の 1 回、それより後は毎回。古い順"""
    found = [r for r in json.loads(_open(HISTORY_URL)) if r.get("output_url")]
    found.sort(key=lambda r: r["run_id"])
    months = set()
    chosen = []
    for run in found:
        month = run["run_id"][:7]
        if run["run_id"] >= WEEKLY_FROM or month not in months:
            chosen.append(run)
        months.add(month)
    return chosen


def _first(properties: dict, *keys: str):
    """keys のうち最初に値（NULL 以外）のあるもの。mart の place の coalesce と同じ"""
    return next((properties[k] for k in keys if properties.get(k) is not None), None)


def _row(spider: str, include_japan: bool, feature: dict) -> dict | None:
    """日本の施設なら状態の行を返す。条件は pipelines/alltheplaces.py の日本の表と同じ"""
    properties = feature.get("properties") or {}
    lon, lat = _point(feature)
    country = properties.get("addr:country")
    in_japan = country in (None, "", "JP") if spider.endswith("_jp") else include_japan and country == "JP"
    if not (
        in_japan
        and isinstance(feature.get("id"), str)
        and lon is not None
        and JAPAN_BBOX["xmin"] <= lon <= JAPAN_BBOX["xmax"]
        and JAPAN_BBOX["ymin"] <= lat <= JAPAN_BBOX["ymax"]
    ):
        return None
    return {
        "place_id": f"{spider}/{feature['id']}",
        "spider": spider,
        "name": _first(properties, "name:ja", "name"),
        "brand_name": _first(properties, "brand:ja", "brand"),
        "branch": _first(properties, "branch:ja", "branch"),
        "latitude": lat,
        "longitude": lon,
    }


def _rows(spider: str, include_japan: bool, payload) -> Iterator[dict]:
    try:
        for feature in ijson.items(payload, "features.item", use_float=True):
            row = _row(spider, include_japan, feature)
            if row:
                yield row
    except ijson.JSONError:
        logger.warning("%s: unreadable GeoJSON, skipped", spider)


def _international(run: dict) -> set[str]:
    """国をまたぐスパイダーのうち日本の施設を持つもの。統計が無い・消えた実行は空"""
    if not run.get("insights_url"):
        return set()
    try:
        return japan_spiders(run["insights_url"])
    except HTTPError as error:
        logger.warning("%s: insights unavailable (%s)", run["run_id"], error)
        return set()


def run_rows(run: dict) -> Iterator[dict]:
    """実行の配布物から日本の施設の行を読む。zip は日本のスパイダーのメンバーだけを Range で読み、
    古い tar.gz は全体を流し読みする。国をまたぐスパイダーは、実行の統計（insights）がある実行だけ読む"""
    international = _international(run)
    url = run["output_url"]
    if url.endswith(".zip"):
        archive = zipfile.ZipFile(io.BufferedReader(RangeFile(url, user_agent=USER_AGENT), 1 << 20))
        for name in archive.namelist():
            spider = name.rsplit("/", 1)[-1].removesuffix(".geojson")
            if name.endswith(".geojson") and (spider.endswith("_jp") or spider in international):
                with archive.open(name) as payload:
                    yield from _rows(spider, spider in international, payload)
        return
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=REQUEST_TIMEOUT) as response, tarfile.open(fileobj=response, mode="r|gz") as archive:
        for member in archive:
            spider = member.name.rsplit("/", 1)[-1].removesuffix(".geojson")
            if member.name.endswith(".geojson") and spider.endswith("_jp"):
                yield from _rows(spider, False, archive.extractfile(member))


def _write_rows(run: dict, path: Path) -> dict[str, int]:
    """実行の日本の施設を NDJSON に書き、スパイダーごとの件数を返す"""
    counts: dict[str, int] = {}
    with path.open("w", encoding="utf-8") as file:
        for row in run_rows(run):
            counts[row["spider"]] = counts.get(row["spider"], 0) + 1
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    return counts


def _write_rows_retrying(run: dict, path: Path) -> dict[str, int]:
    """配信の CDN は Range を断って全体を返すことがあるので、時間をおいて読み直す"""
    for attempt in range(1, READ_TRIES + 1):
        try:
            return _write_rows(run, path)
        except (RangeNotSupported, HTTPError, OSError) as error:
            if attempt == READ_TRIES:
                raise
            logger.info("%s: %s, retrying in %d s", run["run_id"], error, attempt * 30)
            time.sleep(attempt * 30)
    raise AssertionError


def rebuild(con) -> None:
    """過去の実行を古い順に読み、temp.place_history を作る。place_history がまだ無いときに 1 度だけ使う"""
    con.execute(f"create or replace temp table place_history ({COLUMNS})")
    counts: dict[str, int] = {}
    last_full: dict[str, datetime] = {}
    with tempfile.TemporaryDirectory(prefix="atp-history-") as directory:
        path = Path(directory) / "run.ndjson"
        for run in runs():
            at = run_time(run["run_id"])
            try:
                current = _write_rows_retrying(run, path)
            except (HTTPError, OSError, RangeNotSupported, zipfile.BadZipFile, tarfile.TarError) as error:
                # 配布物が消えた・壊れた実行は飛ばす。その実行で施設を閉じない
                logger.warning("%s: unreadable output (%s), skipped", run["run_id"], error)
                continue
            if not current:
                logger.warning("%s: no rows for Japan, skipped", run["run_id"])
                continue
            kept = [
                spider
                for spider, previous in counts.items()
                if previous >= CARRY_MIN_ROWS
                and current.get(spider, 0) < previous / 2
                and (at - last_full[spider]).days <= CARRY_DAYS
            ]
            for spider, n in current.items():
                if spider not in kept:
                    counts[spider] = n
                    last_full[spider] = at
            con.execute(
                "create or replace temp table place_snapshot as "
                + current_sql(
                    f"read_json('{path}', format = 'newline_delimited', columns = {SNAPSHOT_COLUMNS})",
                    "spider <> all(?::varchar[])",
                ),
                [kept],
            )
            con.execute(
                "create or replace temp table place_history_next as "
                + step_sql("temp.place_history", "temp.place_snapshot", f"timestamptz '{at.isoformat()}'", kept)
            )
            con.execute("create or replace temp table place_history as select * from temp.place_history_next")
            logger.info("%s: %d rows, %d spiders kept", run["run_id"], sum(current.values()), len(kept))
    con.execute("drop table if exists temp.place_history_next")
    con.execute("drop table if exists temp.place_snapshot")


def link_facilities(stays: list[tuple]) -> dict[str, str]:
    """同じ施設とみなす place_id をつなぎ、place_id から施設の最初の place_id への対応を返す（自分自身のものは省く）。

    stays は (spider, 緯度, 経度, valid_from, valid_to, place_id, branch) の列。実行のたびに ID を振り直す
    スパイダーがあるので、ある ID が終わった後 CARRY_DAYS 以内に、同じスパイダーの別の ID が同じ位置で始まったらつなぐ。
    同じ位置に複数あれば店舗名の同じものを優先する。同時に載っていた ID どうしはつながない。
    """
    parent: dict[str, str] = {}
    intervals: dict[str, list] = {}
    stays = sorted(stays, key=lambda s: (s[3], s[5]))
    for *_, start, end, place_id, _branch in stays:
        parent[place_id] = place_id
        intervals.setdefault(place_id, []).append((start, end or FOREVER))

    def root(place_id: str) -> str:
        while parent[place_id] != place_id:
            parent[place_id] = parent[parent[place_id]]
            place_id = parent[place_id]
        return place_id

    ended: dict[tuple, list] = {}
    for spider, latitude, longitude, start, end, place_id, branch in stays:
        slots = ended.setdefault((spider, latitude, longitude), [])
        slots[:] = [s for s in slots if (start - s[0]).days <= CARRY_DAYS]
        for slot in sorted(slots, key=lambda s: (s[2] == branch, s[0]), reverse=True):
            old, new = root(slot[1]), root(place_id)
            if slot[0] > start:
                continue
            if old != new:
                if any(a < d and c < b for a, b in intervals[new] for c, d in intervals[old]):
                    continue
                first, later = sorted((old, new), key=lambda r: (min(intervals[r]), r))
                parent[later] = first
                intervals[first] += intervals.pop(later)
            slots.remove(slot)
            break
        if end is not None:
            slots.append((end, place_id, branch))
    return {place_id: root(place_id) for place_id in parent if root(place_id) != place_id}


def with_facilities(con, history: str) -> str:
    """履歴の表に facility_id を足す SQL を返す。対応は temp.place_facility に置く"""
    stays = con.execute(
        f"""
        select spider, latitude, longitude, valid_from, valid_to, place_id, branch
        from {history}
        where place_id in (
            select unnest(list(distinct place_id))
            from {history}
            group by spider, latitude, longitude
            having count(distinct place_id) > 1
        )
        """
    ).fetchall()
    links = link_facilities(stays)
    logger.info("facilities: %d place ids linked to an earlier one", len(links))
    with tempfile.TemporaryDirectory(prefix="atp-facility-") as directory:
        path = Path(directory) / "links.ndjson"
        with path.open("w", encoding="utf-8") as file:
            file.writelines(json.dumps({"place_id": k, "facility_id": v}) + "\n" for k, v in links.items())
        con.execute(
            "create or replace temp table place_facility as select * from read_json("
            f"'{path}', format = 'newline_delimited', columns = {{'place_id': 'VARCHAR', 'facility_id': 'VARCHAR'}})"
        )
    return f"""
        select coalesce(f.facility_id, h.place_id) as facility_id, h.*
        from {history} as h
        left join temp.place_facility as f using (place_id)
    """
