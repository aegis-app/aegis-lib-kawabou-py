"""テスト: 河川観測値・ダムの変換 (Node 版 convert.test.ts の鏡像)。

📌 フィクスチャは Node 版と同一 (2026-11-26 11:20 時点の実データ、
多摩川水系): 水系インデックス・観測所マスタ・水系全体の現在値。
変換は純粋関数のため時計固定は不要。
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_kawabou import (
    RsysConvertContext,
    convert_rsys_tm_list,
    kawabou_date_path,
    level_state_from_tm,
    parse_rsys_index,
    parse_rvr_master,
)

FIXTURES = Path(__file__).parent / "fixtures" / "kawabou"


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def tama_drafts():
    idx = parse_rsys_index(fixture("kawabou-rsys-83030000.json"))
    masters = {83030001: parse_rvr_master(fixture("kawabou-rvrlist-83030001.json"))}
    return convert_rsys_tm_list(
        fixture("kawabou-tm-rsyslist-83030000.json"),
        RsysConvertContext(
            system_name=idx.system_name, river_names=idx.river_names, masters=masters
        ),
    )


class DatePathTest(unittest.TestCase):
    def test_現在観測時刻から日付パスを作る_10分単位切り捨て(self):
        self.assertEqual(kawabou_date_path("2026/11/26 11:25"), "20261126/1120/")
        self.assertEqual(kawabou_date_path("2026/11/26 11:20"), "20261126/1120/")
        self.assertEqual(kawabou_date_path("2026/11/26 00:09"), "20261126/0000/")
        with self.assertRaises(ValueError):
            kawabou_date_path("不明")


class LevelStateTest(unittest.TestCase):
    def test_超過コードと欠測コードから状態を導く(self):
        cases = [
            ({"stgCcd": 0, "stgOvlvl": 0}, ("平常", 0)),
            ({"stgCcd": 0, "stgOvlvl": 10}, ("水防団待機水位超過", 1)),
            ({"stgCcd": 0, "stgOvlvl": 30}, ("氾濫注意水位超過", 2)),
            ({"stgCcd": 0, "stgOvlvl": 60}, ("避難判断水位超過", 3)),
            ({"stgCcd": 0, "stgOvlvl": 80}, ("氾濫危険水位超過", 4)),
            ({"stgCcd": 0, "stgOvlvl": 90}, ("氾濫発生水位超過", 5)),
            # 📌 欠測コード (128以上) が立っていれば超過コードより欠測を優先する
            ({"stgCcd": 140, "stgOvlvl": 90}, ("欠測", -1)),
            ({"stgCcd": None, "stgOvlvl": 0}, ("欠測", -1)),
        ]
        for tm, expected in cases:
            with self.subTest(tm=tm):
                result = level_state_from_tm(tm)
                self.assertEqual((result.level_state, result.state_severity), expected)


class StationMasterTest(unittest.TestCase):
    def test_河川マスタから基準水位を取り出す_多摩川調布橋(self):
        master = parse_rvr_master(fixture("kawabou-rvrlist-83030001.json"))
        chofu = master.stg.get("2132000400004")
        self.assertIsNotNone(chofu)
        self.assertEqual(chofu.name, "調布橋")
        self.assertEqual(
            chofu.thresholds.to_dict(),
            {"standby": 0.2, "caution": 1, "refuge": 1.2, "danger": 1.6, "flood": 3.3},
        )
        self.assertEqual(master.dam.get("0332900700101").name, "白丸調整池")
        self.assertEqual(len(master.rn), 14)

    def test_実rvrlistに座標は無いためマスタ座標はnullのまま(self):
        master = parse_rvr_master(fixture("kawabou-rvrlist-83030001.json"))
        chofu = master.stg.get("2132000400004")
        self.assertIsNone(chofu.lat)
        self.assertIsNone(chofu.lon)
        result = tama_drafts()
        self.assertTrue(all(d.lat is None and d.lon is None for d in result.river_drafts))
        self.assertTrue(all(d.lat is None and d.lon is None for d in result.dam_drafts))

    def test_マスタ行の座標は河川とダムの下書きへ運ばれる(self):
        master = parse_rvr_master(
            {
                "obsList": {
                    "obsStg": [{"obsFcd": "1001", "obsNm": "座標つき水位局", "lat": 35.65, "lon": 139.54}],
                    "obsRn": [{"obsFcd": "1002", "obsNm": "座標つき雨量局", "latitude": "35.66", "longitude": "139.55"}],
                    "obsDam": [{"obsFcd": "1003", "obsNm": "座標つきダム", "obsLat": 35.67, "obsLon": 139.56}],
                }
            }
        )
        self.assertEqual(master.stg.get("1001").lat, 35.65)
        self.assertEqual(master.rn.get("1002").lon, 139.55)  # 文字列の数値も読む
        self.assertEqual(master.dam.get("1003").lat, 35.67)
        result = convert_rsys_tm_list(
            {
                "rvrInfo": [
                    {
                        "rvrCd": 83030001,
                        "tmList": {
                            "tmStg": [{"obsFcd": "1001", "stg": 1.2, "stgCcd": 0, "stgOvlvl": 0, "obsTime": "2026/11/30 12:00"}],
                            "tmRn": [{"obsFcd": "1002", "rnHr": 3, "rnHrCcd": 0, "obsTime": "2026/11/30 12:00"}],
                            "tmDam": [{"obsFcd": "1003", "allDisch": 0, "allDischCcd": 0, "obsTime": "2026/11/30 12:00"}],
                        },
                    }
                ]
            },
            RsysConvertContext(
                system_name="テスト水系",
                river_names={83030001: "テスト川"},
                masters={83030001: master},
            ),
        )
        level = next(d for d in result.river_drafts if d.metric == "level")
        rain = next(d for d in result.river_drafts if d.metric == "rain")
        self.assertEqual(level.lat, 35.65)
        self.assertEqual(rain.lon, 139.55)
        self.assertEqual(result.dam_drafts[0].lat, 35.67)
        self.assertEqual(result.dam_drafts[0].lon, 139.56)

    def test_範囲外のマスタ座標はnullに落とす(self):
        master = parse_rvr_master(
            {"obsList": {"obsStg": [{"obsFcd": "1001", "obsNm": "範囲外局", "lat": 123.4, "lon": 139.5}]}}
        )
        self.assertIsNone(master.stg.get("1001").lat)
        self.assertIsNone(master.stg.get("1001").lon)


class CurrentValuesTest(unittest.TestCase):
    def test_水系全体を水位_雨量_ダムの下書きへ変換する_実フィクスチャ(self):
        result = tama_drafts()
        river_drafts, dam_drafts = result.river_drafts, result.dam_drafts
        # 🌊 水位: 調布橋 (マスタ解決済み)
        chofu = next(d for d in river_drafts if d.station_code == "2132000400004")
        self.assertEqual(chofu.key, "river:level:2132000400004")
        self.assertEqual(chofu.metric, "level")
        self.assertEqual(chofu.station_name, "調布橋")
        self.assertEqual(chofu.river_name, "多摩川")
        self.assertEqual(chofu.system_name, "多摩川")
        self.assertEqual(chofu.value, -2.78)
        self.assertEqual(chofu.observed_at, "2026/11/26 11:20")
        self.assertEqual(chofu.level_state, "平常")
        self.assertEqual(chofu.state_severity, 0)
        self.assertEqual(chofu.thresholds.danger, 1.6)
        # 📌 欠測局 (stgCcd=190、値は 0 のプレースホルダ) は値を None にし、欠測として扱う
        missing = next(d for d in river_drafts if d.station_code == "2132000400091")
        self.assertIsNone(missing.value)
        self.assertEqual(missing.level_state, "欠測")
        self.assertEqual(missing.state_severity, -1)
        # 🌧️ 雨量: 多摩川の雨量観測所は14局、現在値は時間雨量が代表値
        rains = [d for d in river_drafts if d.metric == "rain" and d.river_name == "多摩川"]
        self.assertEqual(len(rains), 14)
        self.assertTrue(
            all(d.key.startswith("river:rain:") and d.level_state == "平常" for d in rains)
        )
        # 🏞️ ダム: 白丸調整池は全項目が欠測コードのため None になり、放流中にならない
        shiromaru = next(d for d in dam_drafts if d.dam_code == "0332900700101")
        self.assertEqual(shiromaru.key, "dam:0332900700101")
        self.assertEqual(shiromaru.name, "白丸調整池")
        self.assertIsNone(shiromaru.storage_level)
        self.assertIsNone(shiromaru.outflow)
        self.assertFalse(shiromaru.discharging)
        # 🏞️ ダム: 管内河川のダム (マスタ未解決) はコード由来の名前で落とさず取り込み、
        # 貯水率は有効容量が欠測のため利水容量で代替される
        ogouchi = next(d for d in dam_drafts if d.dam_code == "2137700700001")
        self.assertEqual(ogouchi.name, "ダム 2137700700001")
        self.assertEqual(ogouchi.storage_level, 511.39)
        self.assertEqual(ogouchi.storage_rate, 68.7)
        self.assertEqual(ogouchi.inflow, 4.01)
        self.assertEqual(ogouchi.outflow, 4.01)
        self.assertTrue(ogouchi.discharging)


if __name__ == "__main__":
    unittest.main()
