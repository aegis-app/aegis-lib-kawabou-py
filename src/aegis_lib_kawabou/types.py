"""河川・ダム観測値のイベント型 (Node 版 aegis-lib-kawabou の types の Python 版)。

📌 封筒 (A2sEventBase) を含むフィールド名・規則は Node 版と同一に
保ち、`to_dict()` は Node 版のオブジェクトと同じ camelCase の
フィールド名で辞書を返す (言語間契約。tests/test_contract.py で
Node 版の出力と一致することを固定している)。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# 📌 基準水位との比較状態。水位はテレメータの超過レベルコードと
# 欠測コードから導く。雨量には基準水位の概念が無いため、欠測で
# なければ「平常」として扱う
RiverLevelState = Literal[
    "平常",
    "水防団待機水位超過",
    "氾濫注意水位超過",
    "避難判断水位超過",
    "氾濫危険水位超過",
    "氾濫発生水位超過",
    "欠測",
]


@dataclass
class RiverThresholds:
    """基準水位 (m、水位観測所のみ。観測所マスタの rsrvStg / warnStg /
    spclWarnStg / dngStg / fldStg)。設定が無い・マスタ未解決の観測所
    では全て None。雨量観測所ではすべて None。
    """

    standby: float | None = None
    caution: float | None = None
    refuge: float | None = None
    danger: float | None = None
    flood: float | None = None

    def to_dict(self) -> dict:
        return {
            "standby": self.standby,
            "caution": self.caution,
            "refuge": self.refuge,
            "danger": self.danger,
            "flood": self.flood,
        }


@dataclass
class RiverDraft:
    """河川観測値の下書き (封筒の id / source / sources /
    received_at / updated_at を除いたもの。Node 版 RiverDraft 相当)。
    """

    kind: Literal["river"]
    # 🌍 同一視キー ("river:<metric>:<観測所コード>")
    key: str
    # 📌 観測種別: "level" = 水位観測所 / "rain" = 雨量観測所
    metric: Literal["level", "rain"]
    # 📍 観測所コード (川の防災情報の obsFcd、13桁)
    station_code: str
    # 📍 観測所名 (観測所マスタから解決。解決できなければ「観測所 <コード>」)
    station_name: str
    # 🏞️ 河川名
    river_name: str
    # 🏞️ 水系名
    system_name: str
    # 📍 観測所の座標 (10進数)。現行の川の防災情報 JSON は座標
    # フィールドを一切持たないため常に None (判断記録 15)
    lat: float | None
    lon: float | None
    # 🌊 現在値: 水位は水位 (m)、雨量は時間雨量 (mm)。欠測時は None
    value: float | None
    # 🌧️ 10分雨量 (mm)。雨量観測所のみが持ち、水位観測所では None
    rain10m: float | None
    # 🕐 観測時刻 (原表記 "2026/11/26 11:20")
    observed_at: str
    # 🕐 代表時刻 (= observed_at)
    time: str
    # 📌 基準水位との比較状態
    level_state: RiverLevelState
    # 📌 状態の数値化: 平常=0 / 水防団待機=1 / 氾濫注意=2 / 避難判断=3 /
    # 氾濫危険=4 / 氾濫発生=5 / 欠測=-1 (不明として扱う)
    state_severity: int
    # 📏 基準水位 (水位観測所のみ)
    thresholds: RiverThresholds

    def to_dict(self) -> dict:
        """Node 版のオブジェクトと同一形状 (camelCase) の辞書。"""
        return {
            "kind": self.kind,
            "key": self.key,
            "metric": self.metric,
            "stationCode": self.station_code,
            "stationName": self.station_name,
            "riverName": self.river_name,
            "systemName": self.system_name,
            "lat": self.lat,
            "lon": self.lon,
            "value": self.value,
            "rain10m": self.rain10m,
            "observedAt": self.observed_at,
            "time": self.time,
            "levelState": self.level_state,
            "stateSeverity": self.state_severity,
            "thresholds": self.thresholds.to_dict(),
        }


@dataclass
class RiverEvent(RiverDraft):
    """河川観測値イベント (封筒つき。Node 版 RiverEvent 相当)。

    封筒フィールド (id / source / sources / received_at /
    updated_at) はハブのストアが割り当てるため、下書き
    (RiverDraft) には含まれない。
    """

    id: str = ""
    source: str = ""
    sources: tuple[str, ...] = ()
    received_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        base = super().to_dict()
        return {
            "kind": base["kind"],
            "id": self.id,
            "key": base["key"],
            "source": self.source,
            "sources": list(self.sources),
            **{k: v for k, v in base.items() if k not in ("kind", "key")},
            "receivedAt": self.received_at,
            "updatedAt": self.updated_at,
        }


@dataclass
class DamDraft:
    """ダム諸量の下書き (封筒を除いたもの。Node 版 DamDraft 相当)。"""

    kind: Literal["dam"]
    # 🌍 同一視キー ("dam:<ダムコード>")
    key: str
    # 📍 ダムコード (川の防災情報の obsFcd、13桁)
    dam_code: str
    # 📍 ダム名 (観測所マスタから解決。解決できなければ「ダム <コード>」)
    name: str
    # 🏞️ 河川名
    river_name: str
    # 🏞️ 水系名
    system_name: str
    # 📍 ダムの座標。river と同じく現行の上流 JSON に無いため常に None
    lat: float | None
    lon: float | None
    # 🌊 貯水位 (m、テレメータ storLvl)。欠測時は None
    storage_level: float | None
    # 🌊 貯水率 (%)。有効容量貯水率 (storPcntEff) を優先し、取れなければ
    # 利水容量貯水率 (storPcntIrr) で代替する。欠測時は None
    storage_rate: float | None
    # 🌊 全流入量 (m³/s、テレメータ allSink)。欠測時は None
    inflow: float | None
    # 🌊 全放流量 (m³/s、テレメータ allDisch)。欠測時は None
    outflow: float | None
    # 📌 放流中かどうか (放流量が欠測でなく 0 より大きい)
    discharging: bool
    # 🕐 観測時刻 (原表記 "2026/11/26 11:10")
    observed_at: str
    # 🕐 代表時刻 (= observed_at)
    time: str

    def to_dict(self) -> dict:
        """Node 版のオブジェクトと同一形状 (camelCase) の辞書。"""
        return {
            "kind": self.kind,
            "key": self.key,
            "damCode": self.dam_code,
            "name": self.name,
            "riverName": self.river_name,
            "systemName": self.system_name,
            "lat": self.lat,
            "lon": self.lon,
            "storageLevel": self.storage_level,
            "storageRate": self.storage_rate,
            "inflow": self.inflow,
            "outflow": self.outflow,
            "discharging": self.discharging,
            "observedAt": self.observed_at,
            "time": self.time,
        }


@dataclass
class DamEvent(DamDraft):
    """ダム諸量イベント (封筒つき。Node 版 DamEvent 相当)。"""

    id: str = ""
    source: str = ""
    sources: tuple[str, ...] = ()
    received_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        base = super().to_dict()
        return {
            "kind": base["kind"],
            "id": self.id,
            "key": base["key"],
            "source": self.source,
            "sources": list(self.sources),
            **{k: v for k, v in base.items() if k not in ("kind", "key")},
            "receivedAt": self.received_at,
            "updatedAt": self.updated_at,
        }
