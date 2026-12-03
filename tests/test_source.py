"""テスト: 河川・ダムの取得層 (Node 版 source.test.ts の鏡像)。

フィクスチャは変換テストと同じ多摩川水系の実データを使う。
"""

import json
import re
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_kawabou import KawabouMasterResolver, KawabouShardRotation, fetch_river_snapshot

FIXTURES = Path(__file__).parent / "fixtures" / "kawabou"


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def tama_fetch(url: str):
    if "tmCrntTime" in url:
        return {"crntObsTime": "2026/11/26 11:25"}
    if "rsyslist" in url:
        return fixture("kawabou-tm-rsyslist-83030000.json")
    if "idx/rsys/rsys" in url:
        return fixture("kawabou-rsys-83030000.json")
    if "rvrlist" in url:
        return fixture("kawabou-rvrlist-83030001.json")
    raise AssertionError(f"unexpected fetch: {url}")


class RiverSnapshotTest(unittest.TestCase):
    def test_現在値がマスタ解決つきで変換され水系単位の失敗はfailuresに残る(self):
        resolver = KawabouMasterResolver(fetch_json=tama_fetch)
        resolver.load_rsys_codes([83030000])
        snapshot = fetch_river_snapshot(fetch_json=tama_fetch, resolver=resolver)
        self.assertEqual(snapshot.fetched_systems, 1)
        self.assertEqual(len(snapshot.failures), 0)
        self.assertGreater(len(snapshot.river_drafts) + len(snapshot.dam_drafts), 0)
        self.assertTrue(all(d.system_name == "多摩川" for d in snapshot.dam_drafts))

        def failing(url: str):
            if "rsyslist" in url:
                raise RuntimeError("system down")
            return tama_fetch(url)

        failed = fetch_river_snapshot(fetch_json=failing, resolver=resolver)
        self.assertEqual(failed.fetched_systems, 0)
        self.assertEqual(len(failed.failures), 1)
        self.assertEqual(failed.failures[0].rsys_code, 83030000)

    def test_マスタ取得に失敗しても解決器は例外にせずフォールバックで続ける(self):
        def down(url: str):
            raise RuntimeError("master down")

        resolver = KawabouMasterResolver(fetch_json=down)
        idx = resolver.ensure_rsys_index(83030000)
        self.assertEqual(idx.system_name, "")
        master = resolver.ensure_river_master(83030001)
        self.assertEqual(len(master.stg), 0)

    def test_現在値jsonの構造が壊れた水系は取得完了に数えずfailuresに残る_判断記録37(self):
        def broken(url: str):
            if "tmCrntTime" in url:
                return {"crntObsTime": "2026/11/26 11:25"}
            if "rsyslist" in url:
                return {"unexpected": True}  # rvrInfo 配列が無い
            raise AssertionError(f"unexpected fetch: {url}")

        resolver = KawabouMasterResolver(fetch_json=broken)
        resolver.load_rsys_codes([83030000])
        snapshot = fetch_river_snapshot(fetch_json=broken, resolver=resolver)
        self.assertEqual(snapshot.fetched_systems, 0)
        self.assertEqual(len(snapshot.failures), 1)
        self.assertEqual(snapshot.failures[0].rsys_code, 83030000)
        self.assertIn("rvrInfo", snapshot.failures[0].message)


class SyntheticWorld:
    """分割巡回テスト用の合成世界 (Node 版 syntheticWorld の鏡像)。

    1水系 = 水位観測所1局の合成現在値を返し、水系別の現在値
    リクエスト回数を数える。失敗させる水系を差し替えられる。
    """

    def __init__(self, system_count: int = 20):
        self.codes = [90000001 + i for i in range(system_count)]
        self.tm_fetches: dict[int, int] = {}
        self.failing: set[int] = set()

    def fetch(self, url: str):
        if "tmCrntTime" in url:
            return {"crntObsTime": "2026/11/26 11:25"}
        m = re.search(r"rsyslist/\d+/\d+/(\d+)\.json$", url)
        if m:
            code = int(m.group(1))
            self.tm_fetches[code] = self.tm_fetches.get(code, 0) + 1
            if code in self.failing:
                raise RuntimeError("system down")
            return {
                "rvrInfo": [
                    {
                        "rvrCd": code,
                        "tmList": {
                            "tmStg": [
                                {
                                    "obsFcd": f"{code}001",
                                    "stg": 1.5,
                                    "stgCcd": 0,
                                    "obsTime": "2026/11/26 11:20",
                                }
                            ]
                        },
                    }
                ]
            }
        if "idx/rsys/rsys" in url:
            return {}
        if "rvrlist" in url:
            return {}
        raise AssertionError(f"unexpected fetch: {url}")

    @property
    def total_tm_fetches(self) -> int:
        return sum(self.tm_fetches.values())

    def resolver(self) -> KawabouMasterResolver:
        resolver = KawabouMasterResolver(fetch_json=self.fetch)
        resolver.load_rsys_codes(self.codes)
        return resolver


class ShardRotationTest(unittest.TestCase):
    def test_既定のシャード数は10でコールドスタートの初回はシャード0だけを取得する(self):
        world = SyntheticWorld(20)
        rotation = KawabouShardRotation()
        self.assertEqual(rotation.shard_count, 10)

        snapshot = fetch_river_snapshot(
            fetch_json=world.fetch, resolver=world.resolver(), rotation=rotation
        )
        # 20水系 ÷ 10シャード = 1シャード2水系。全件巡回 (20件) にはならない
        self.assertEqual(world.total_tm_fetches, 2)
        self.assertEqual(snapshot.shard_index, 0)
        self.assertEqual(snapshot.shard_count, 10)
        self.assertEqual(snapshot.fetched_systems, 2)
        self.assertEqual(snapshot.cached_systems, 2)
        self.assertEqual(len(snapshot.river_drafts), 2)

    def test_k回の呼び出しで全水系をちょうど1回ずつ巡り統合スナップショットが育つ(self):
        world = SyntheticWorld(20)
        resolver = world.resolver()
        rotation = KawabouShardRotation(shard_count=4)

        first = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)
        self.assertEqual(first.shard_index, 0)
        self.assertEqual(len(first.river_drafts), 5)  # 20 ÷ 4 = 5水系分
        second = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)
        self.assertEqual(second.shard_index, 1)
        # 🧩 別シャードの観測所が統合スナップショットに同居する
        self.assertEqual(len(second.river_drafts), 10)
        first_systems = {d.station_code[:8] for d in first.river_drafts}
        second_systems = {d.station_code[:8] for d in second.river_drafts}
        self.assertTrue(first_systems <= second_systems)

        fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)
        fourth = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)
        self.assertEqual(fourth.shard_index, 3)
        self.assertEqual(fourth.cached_systems, 20)
        self.assertEqual(len(fourth.river_drafts), 20)
        # ✅ K 回で全水系をちょうど1回ずつ取得した (重複巡回なし)
        self.assertEqual(world.total_tm_fetches, 20)
        self.assertTrue(all(n == 1 for n in world.tm_fetches.values()))

        # 🔁 5回目はシャード0へ戻り、その5水系だけを再取得する
        fifth = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)
        self.assertEqual(fifth.shard_index, 0)
        self.assertEqual(world.total_tm_fetches, 25)
        self.assertEqual(len(fifth.river_drafts), 20)  # 統合は全水系のまま

    def test_シャード内の失敗はfailuresに残りその水系は前回値で統合に残る(self):
        world = SyntheticWorld(4)
        resolver = world.resolver()
        rotation = KawabouShardRotation(shard_count=2)

        # シャード0 = 位置0・2の水系 (90000001, 90000003) を先に取り込む
        first = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)
        self.assertEqual(first.cached_systems, 2)
        # シャード1を取り込み、カーソルをシャード0へ戻す
        fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)

        # シャード0の再取得で 90000001 を失敗させる
        world.failing.add(90000001)
        third = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, rotation=rotation)
        self.assertEqual(third.shard_index, 0)
        self.assertEqual(third.fetched_systems, 1)  # 90000003 のみ成功
        self.assertEqual(len(third.failures), 1)
        self.assertEqual(third.failures[0].rsys_code, 90000001)
        # 📌 失敗した水系も前回値で統合スナップショットに残る (落ちない)
        self.assertEqual(third.cached_systems, 4)
        self.assertTrue(any(d.station_code.startswith("90000001") for d in third.river_drafts))

    def test_rotationを保持しない呼び出しは毎回コールドスタートになる(self):
        world = SyntheticWorld(20)
        resolver = world.resolver()
        a = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, shard_count=4)
        b = fetch_river_snapshot(fetch_json=world.fetch, resolver=resolver, shard_count=4)
        self.assertEqual(a.shard_index, 0)
        self.assertEqual(b.shard_index, 0)
        self.assertEqual(b.cached_systems, 5)
        self.assertEqual(world.total_tm_fetches, 10)  # 同じシャード0を2回


if __name__ == "__main__":
    unittest.main()
