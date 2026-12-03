"""契約テスト: Node 版 aegis-lib-kawabou との出力一致 (言語間契約)。

tests/fixtures/expected/ は Node 版 (dist ビルド) の変換器・巡回を
実フィクスチャへ通して得た出力そのもの。Python 版の出力
(to_dict() の辞書) がこれと完全一致することを固定する。
期待値の再生成は Node 版リポジトリで変換器をビルドし、
parseRvrMaster / parseRsysIndex / convertRsysTmList /
fetchRiverSnapshot の戻り値を JSON 化する (手順は README 参照)。

📌 表現差の扱い:
- フィールド名は Node 版と同じ camelCase (to_dict が変換する)
- 数値は IEEE 754 倍精度で両言語とも同一に往復する。整数は
  Python では int、期待値 JSON では数値として読み、== で一致する
- マスタの対応表は [コード, 値] の組のリストとして比較し、
  挿入順 (ファイル順) まで一致を固定する
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_kawabou import (
    KawabouMasterResolver,
    RsysConvertContext,
    convert_rsys_tm_list,
    fetch_river_snapshot,
    parse_rsys_index,
    parse_rvr_master,
)

FIXTURES = Path(__file__).parent / "fixtures"
KAWABOU = FIXTURES / "kawabou"
EXPECTED = FIXTURES / "expected"


def load(base: Path, name: str):
    return json.loads((base / name).read_text(encoding="utf-8"))


def tama_fetch(url: str):
    if "tmCrntTime" in url:
        return {"crntObsTime": "2026/11/26 11:25"}
    if "rsyslist" in url:
        return load(KAWABOU, "kawabou-tm-rsyslist-83030000.json")
    if "idx/rsys/rsys" in url:
        return load(KAWABOU, "kawabou-rsys-83030000.json")
    if "rvrlist" in url:
        return load(KAWABOU, "kawabou-rvrlist-83030001.json")
    raise AssertionError(f"unexpected fetch: {url}")


class NodeContractTest(unittest.TestCase):
    def test_観測所マスタが_node版と完全一致する(self):
        master = parse_rvr_master(load(KAWABOU, "kawabou-rvrlist-83030001.json"))
        actual = {
            section: [[code, m.to_dict()] for code, m in getattr(master, section).items()]
            for section in ("stg", "rn", "dam")
        }
        self.assertEqual(actual, load(EXPECTED, "master-83030001.json"))

    def test_水系インデックスが_node版と一致する(self):
        idx = parse_rsys_index(load(KAWABOU, "kawabou-rsys-83030000.json"))
        self.assertEqual(idx.to_dict(), load(EXPECTED, "rsys-index.json"))

    def test_多摩川水系の下書きが_node版と完全一致する(self):
        idx = parse_rsys_index(load(KAWABOU, "kawabou-rsys-83030000.json"))
        masters = {83030001: parse_rvr_master(load(KAWABOU, "kawabou-rvrlist-83030001.json"))}
        result = convert_rsys_tm_list(
            load(KAWABOU, "kawabou-tm-rsyslist-83030000.json"),
            RsysConvertContext(
                system_name=idx.system_name, river_names=idx.river_names, masters=masters
            ),
        )
        self.assertEqual(result.to_dict(), load(EXPECTED, "tama-drafts.json"))

    def test_巡回スナップショットが_node版と完全一致する(self):
        resolver = KawabouMasterResolver(fetch_json=tama_fetch)
        resolver.load_rsys_codes([83030000])
        snapshot = fetch_river_snapshot(fetch_json=tama_fetch, resolver=resolver)
        self.assertEqual(snapshot.to_dict(), load(EXPECTED, "source-snapshot.json"))


if __name__ == "__main__":
    unittest.main()
