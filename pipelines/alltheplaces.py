"""AllThePlaces の配布 zip から日本と全世界の施設を取り出す。"""

import gzip
import json
import logging
import shutil
import zipfile
from collections.abc import Iterator
from pathlib import Path
from tempfile import SpooledTemporaryFile, TemporaryDirectory
from typing import TextIO

import ijson

from shared.fetch import download, fetch, replacing

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-alltheplaces (+https://github.com/queria-io/dataset-alltheplaces)"
HISTORY_URL = "https://data.alltheplaces.xyz/runs/history.json"

OUTPUT_DIR = Path("data/places")

# 日本の外接矩形。端は沖ノ鳥島 北緯 20.42 / 択捉島 北緯 45.55 /
# 与那国島 東経 122.93 / 南鳥島 東経 153.98
JAPAN_BBOX = {"xmin": 122.0, "xmax": 154.5, "ymin": 20.0, "ymax": 46.0}

REQUEST_TIMEOUT = 120

# 住所のみの行を施設として公開しない。分類に使うタグは stg_place_world とそろえる。
POI_TAGS = frozenset((
    "name", "brand", "operator", "shop", "amenity", "leisure", "tourism", "office",
    "healthcare", "craft", "emergency", "man_made", "public_transport", "railway",
))
# 世界表に使うタグだけを残す。@source_uri は公開用の URL ではない。
WORLD_PROPERTY_KEYS = frozenset(
    (
        "name", "brand", "brand:wikidata", "branch", "operator", "ref",
        "addr:country", "addr:full", "addr:street_address", "addr:city", "addr:state",
        "addr:province", "addr:postcode", "phone", "website", "opening_hours", "end_date",
    )
) | POI_TAGS


def _open(url: str) -> bytes:
    return fetch(url, user_agent=USER_AGENT, timeout=REQUEST_TIMEOUT)


def latest_run() -> dict:
    """配布物のそろった実行のうち、開始が最も新しいもの。latest.json は最後に終わった実行を指し、
    長引いた前の週の実行に戻ることがあるので使わない。"""
    run = max((r for r in json.loads(_open(HISTORY_URL)) if r.get("output_url")), key=lambda r: r["run_id"])
    logger.info("AllThePlaces run %s (%d spiders)", run["run_id"], run["spiders"])
    return run


def japan_spiders(insights_url: str) -> set[str]:
    """実行の統計から、日本の施設を持つスパイダーを集める。"""
    insights = json.loads(_open(insights_url))["data"]
    spiders = set()
    for brand in insights:
        spiders.update((brand.get("atp_splits") or {}).get("JP", {}))
    return spiders


def _features(archive: zipfile.ZipFile, spider: str) -> Iterator[dict]:
    member = archive.getinfo(f"output/{spider}.geojson")
    if member.file_size:
        # 自治体の住所を含むメンバーは 2GB を超えることがあるので、1 地点ずつ読む。
        with archive.open(member) as payload:
            yield from ijson.items(payload, "features.item", use_float=True)


def _point(feature: dict) -> tuple[float | None, float | None]:
    geometry = feature.get("geometry") or {}
    coordinates = geometry.get("coordinates") or ()
    if geometry.get("type") != "Point" or len(coordinates) < 2:
        return None, None
    lon, lat = coordinates[:2]
    if not (
        type(lon) in (float, int)
        and type(lat) in (float, int)
        and -180 <= lon <= 180
        and -90 <= lat <= 90
    ):
        return None, None
    return lon, lat


def _write_rows(
    archive: zipfile.ZipFile,
    run: dict,
    japanese_spiders: set[str],
    japan_file: TextIO,
    world_file: TextIO,
) -> tuple[int, int]:
    in_archive = {
        Path(name).stem
        for name in archive.namelist()
        if Path(name).parent == Path("output") and name.endswith(".geojson")
    }
    domestic = {spider for spider in in_archive if spider.endswith("_jp")}
    international = japanese_spiders - domestic
    for spider in sorted(international - in_archive):
        logger.warning("%s: not in archive", spider)
    logger.info("spiders: %d world, %d _jp, %d with JP in insights", len(in_archive), len(domestic), len(international))

    japan_rows = world_rows = 0
    for spider in sorted(in_archive):
        # 壊れた GeoJSON は従来どおりスパイダー単位で除く。読み終わってから出力へ足す。
        with (
            SpooledTemporaryFile(max_size=1 << 20, mode="w+t", encoding="utf-8") as japan_spider,
            SpooledTemporaryFile(max_size=1 << 20, mode="w+t", encoding="utf-8") as world_spider,
        ):
            try:
                japan_count, world_count = _write_spider(
                    archive, run, spider, spider in international, japan_spider, world_spider
                )
            except ijson.JSONError:
                logger.warning("%s: unreadable GeoJSON, skipped", spider)
                continue
            japan_spider.seek(0)
            world_spider.seek(0)
            shutil.copyfileobj(japan_spider, japan_file)
            shutil.copyfileobj(world_spider, world_file)
        japan_rows += japan_count
        world_rows += world_count
        logger.info("%s: %d Japan, %d world", spider, japan_count, world_count)
    return japan_rows, world_rows


def _write_spider(
    archive: zipfile.ZipFile,
    run: dict,
    spider: str,
    include_japan: bool,
    japan_file: TextIO,
    world_file: TextIO,
) -> tuple[int, int]:
    japan_ids = set()
    world_ids = set()
    for feature in _features(archive, spider):
        place_id = feature.get("id")
        properties = feature.get("properties") or {}
        lon, lat = _point(feature)
        row = {
            "id": place_id,
            "spider": spider,
            "lon": lon,
            "lat": lat,
            "run_id": run["run_id"],
        }
        if (
            isinstance(place_id, str) and place_id and place_id not in world_ids
            and any(properties.get(tag) for tag in POI_TAGS)
        ):
            world_ids.add(place_id)
            world_row = row | {
                "properties": {k: v for k, v in properties.items() if k in WORLD_PROPERTY_KEYS},
                "source_url": run["output_url"],
            }
            world_file.write(json.dumps(world_row, ensure_ascii=False, separators=(",", ":")) + "\n")

        country = properties.get("addr:country")
        in_japan = country in (None, "", "JP") if spider.endswith("_jp") else include_japan and country == "JP"
        if (
            in_japan
            and lon is not None and lat is not None
            and JAPAN_BBOX["xmin"] <= lon <= JAPAN_BBOX["xmax"]
            and JAPAN_BBOX["ymin"] <= lat <= JAPAN_BBOX["ymax"]
            and place_id not in japan_ids
        ):
            japan_ids.add(place_id)
            # @source_uri はサイトに埋め込まれた API キーを含むことがある。
            japan_row = row | {"properties": {k: v for k, v in properties.items() if k != "@source_uri"}}
            japan_file.write(json.dumps(japan_row, ensure_ascii=False) + "\n")
    return len(japan_ids), len(world_ids)


def download_places(run: dict) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    japanese_spiders = japan_spiders(run["insights_url"])
    # 世界表は全スパイダーを使うため、配布 zip を一度取得する。
    with TemporaryDirectory(prefix="atp-", dir=OUTPUT_DIR) as temp_dir:
        path = Path(temp_dir) / "output.zip"
        size = download(run["output_url"], path, user_agent=USER_AGENT, timeout=REQUEST_TIMEOUT)
        logger.info("downloaded %s (%d bytes)", path, size)
        with (
            zipfile.ZipFile(path) as archive,
            replacing(OUTPUT_DIR / "place.ndjson") as japan_partial,
            replacing(OUTPUT_DIR / "place_world.ndjson.gz") as world_partial,
            japan_partial.open("w", encoding="utf-8") as japan_file,
            gzip.open(world_partial, "wt", encoding="utf-8", compresslevel=1) as world_file,
        ):
            japan_rows, world_rows = _write_rows(archive, run, japanese_spiders, japan_file, world_file)
            if not japan_rows or not world_rows:
                raise RuntimeError(
                    f"run {run['run_id']} is empty for a required region: "
                    f"{japan_rows} Japan, {world_rows} world"
                )
            logger.info("places: %d Japan, %d world", japan_rows, world_rows)
