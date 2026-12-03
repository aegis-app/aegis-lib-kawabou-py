"""テスト: 河川・ダムの取得層 (Node 版 source.test.ts の鏡像)。

フィクスチャは変換テストと同じ多摩川水系の実データを使う。
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_kawabou import KawabouMasterResolver, fetch_river_snapshot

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


if __name__ == "__main__":
    unittest.main()
