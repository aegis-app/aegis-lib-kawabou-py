"""川の防災情報の変換 (水位・雨量・ダム) (Python 版)。

Node 版 aegis-lib-kawabou の convert.ts の移植。国土交通省
「川の防災情報」(https://www.river.go.jp/) のサイト内部 JSON を
共通フォーマットへ変換する。公式 API ではないため、取得間隔は
元データの10分粒度に合わせる (取得は source の領分で、ここは
純粋な変換と URL の組み立てだけを行う)。
⚠️ 値は速報値 (未精査) で異常値を含み得る。出典: 国土交通省
川の防災情報。

📌 Node 版との対応・表現差:
- `kawabou_date_path` は読めない表記で ValueError を送出する
  (Node 版は Error を throw する。文面は同一)
- 数値キー (河川コード等) は整数値なら int に正規化して辞書の
  キーにする (JavaScript の数値キーと JSON 表記の双方に揃える)
- 観測所コードの文字列化は JavaScript の String() の主要な形を
  再現する (None → ""、bool → "true"/"false"、整数値は小数点なし)。
  実データの obsFcd は文字列か整数のため、この範囲で一致する
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from aegis_lib_core import num_or_null

from .types import DamDraft, RiverDraft, RiverLevelState, RiverThresholds

# 🌐 JSON 配置ベース (files: 観測データ系 / system: 現在時刻系)
KAWABOU_FILES_BASE = "https://www.river.go.jp/kawabou/file/files"
KAWABOU_SYSTEM_BASE = "https://www.river.go.jp/kawabou/file/system"


# ------------------------------------------
# 🌐 URL ビルダー
# ------------------------------------------
def build_tm_crnt_time_url() -> str:
    return f"{KAWABOU_SYSTEM_BASE}/tmCrntTime.json"


def build_pref_rsys_index_url(pref_code: int) -> str:
    return f"{KAWABOU_FILES_BASE}/obslist/idx/rsys/pref/{pref_code}.json"


def build_rsys_index_url(rsys_code: int) -> str:
    return f"{KAWABOU_FILES_BASE}/obslist/idx/rsys/rsys/{rsys_code}.json"


def build_rvr_master_url(river_code: int) -> str:
    return f"{KAWABOU_FILES_BASE}/obslist/obs/rvrlist/{river_code}.json"


def build_rsys_tm_list_url(date_path: str, rsys_code: int) -> str:
    return f"{KAWABOU_FILES_BASE}/obslist/tm/rsyslist/{date_path}{rsys_code}.json"


# 📍 川防の都道府県コード (生成規則: 北海道は地方別に 101〜105、
# 他県は都道府県番号 (2〜47) ×100+1)
KAWABOU_PREF_CODES: tuple[int, ...] = (101, 102, 103, 104, 105) + tuple(
    (i + 2) * 100 + 1 for i in range(46)
)

_KAWABOU_TIME_RE = re.compile(r"^(\d{4})/(\d{2})/(\d{2}) (\d{2}):(\d{2})")


def _js_number_str(n: float) -> str:
    """JavaScript の String(number) の主要な形 (整数は小数点なし)。"""
    if math.isfinite(n) and n == int(n) and abs(n) < 1e21:
        return str(int(n))
    return repr(n)


def _js_str(v: object) -> str:
    """JavaScript の String(v ?? "") の再現 (観測所コード用)。"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return _js_number_str(v)
    return str(v)


def _num_key(n: float) -> int | float:
    """辞書キー用の数値正規化 (整数値は int にする)。"""
    return int(n) if float(n).is_integer() else n


def kawabou_date_path(crnt_obs_time: str) -> str:
    """現在観測時刻 ("2026/11/26 11:25") から rsyslist の日付パス
    ("20261126/1120/") を作る。分は10分単位に切り捨てる。読めない
    表記では ValueError (呼び出し側でポーリング全体の失敗として
    扱い、前回状態を保持する)。
    """
    s = crnt_obs_time if isinstance(crnt_obs_time, str) else ""
    m = _KAWABOU_TIME_RE.match(s)
    if not m:
        raise ValueError(f"現在観測時刻を読めませんでした: {s}")
    minute = (int(m.group(5)) // 10) * 10
    return f"{m.group(1)}{m.group(2)}{m.group(3)}/{m.group(4)}{minute:02d}/"


# ------------------------------------------
# 📏 状態の導出 (水位)
# ------------------------------------------
def is_missing_code(ccd: object) -> bool:
    """テレメータの欠測コード判定 (null または 128 以上は欠測)。"""
    n = num_or_null(ccd)
    return n is None or n >= 128


def _value_or_null(v: object, ccd: object) -> float | None:
    """値の有効性: 欠測コードでない場合のみ数値を採用する。"""
    if is_missing_code(ccd):
        return None
    return num_or_null(v)


@dataclass
class LevelStateResult:
    """level_state_from_tm の戻り (Node 版の {levelState, stateSeverity})。"""

    level_state: RiverLevelState
    state_severity: int

    def to_dict(self) -> dict:
        return {"levelState": self.level_state, "stateSeverity": self.state_severity}


def level_state_from_tm(
    tm_stg: object, master: "StationMaster | None" = None
) -> LevelStateResult:
    """超過レベルコード (stgOvlvl) → 状態の導出。

    欠測コードが立っていれば超過コードより欠測を優先する。超過
    コードが無いデータでは観測所マスタの基準水位との比較で代替
    する。マスタは引数で渡す (Node 版は tmStg の __master 経由。
    引数が None のときは tm_stg の "__master" キーも見る)。
    """
    tm = tm_stg if isinstance(tm_stg, dict) else {}
    if is_missing_code(tm.get("stgCcd")):
        return LevelStateResult("欠測", -1)
    ovlvl = num_or_null(tm.get("stgOvlvl"))
    if ovlvl is not None:
        if ovlvl >= 90:
            return LevelStateResult("氾濫発生水位超過", 5)
        if ovlvl >= 70:
            return LevelStateResult("氾濫危険水位超過", 4)
        if ovlvl >= 50:
            return LevelStateResult("避難判断水位超過", 3)
        if ovlvl >= 20:
            return LevelStateResult("氾濫注意水位超過", 2)
        if ovlvl >= 10:
            return LevelStateResult("水防団待機水位超過", 1)
        return LevelStateResult("平常", 0)
    # 📌 超過コードが無いデータでは基準水位との比較で代替する
    stg = num_or_null(tm.get("stg"))
    if master is None:
        candidate = tm.get("__master")
        master = candidate if isinstance(candidate, StationMaster) else None
    if stg is not None and master is not None and master.thresholds is not None:
        t = master.thresholds
        if t.flood is not None and stg >= t.flood:
            return LevelStateResult("氾濫発生水位超過", 5)
        if t.danger is not None and stg >= t.danger:
            return LevelStateResult("氾濫危険水位超過", 4)
        if t.refuge is not None and stg >= t.refuge:
            return LevelStateResult("避難判断水位超過", 3)
        if t.caution is not None and stg >= t.caution:
            return LevelStateResult("氾濫注意水位超過", 2)
        if t.standby is not None and stg >= t.standby:
            return LevelStateResult("水防団待機水位超過", 1)
    return LevelStateResult("平常", 0)


# ------------------------------------------
# 📍 観測所マスタ (河川別の rvrlist) の変換
# ------------------------------------------
@dataclass
class StationMaster:
    """観測所1件分のマスタ。"""

    # 📍 観測所名
    name: str
    # 📏 基準水位 (水位観測所のみ。それ以外は None)
    thresholds: RiverThresholds | None
    # 📍 観測所の座標。現行の rvrlist には座標フィールドが無いため
    # 常に None (判断記録 15)
    lat: float | None
    lon: float | None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "thresholds": self.thresholds.to_dict() if self.thresholds is not None else None,
            "lat": self.lat,
            "lon": self.lon,
        }


@dataclass
class RiverMaster:
    """河川1件分の観測所マスタ (種別ごとの対応表)。"""

    stg: dict[str, StationMaster] = field(default_factory=dict)
    rn: dict[str, StationMaster] = field(default_factory=dict)
    dam: dict[str, StationMaster] = field(default_factory=dict)


def _master_coord(el: dict) -> tuple[float | None, float | None]:
    """マスタ行から座標ペアを読む。想定キー名のペアを順に試し、
    有限数かつ範囲内のペアだけを採用する。
    """
    for lat_key, lon_key in (("lat", "lon"), ("latitude", "longitude"), ("obsLat", "obsLon")):
        lat = num_or_null(el.get(lat_key))
        lon = num_or_null(el.get(lon_key))
        if (
            lat is not None
            and lon is not None
            and -90 <= lat <= 90
            and -180 <= lon <= 180
        ):
            return lat, lon
    return None, None


def parse_rvr_master(data: object) -> RiverMaster:
    """rvrlist の1河川分を観測所コード → マスタ の対応に変換する。"""
    out = RiverMaster()
    if not isinstance(data, dict):
        return out
    obs_list = data.get("obsList")
    if not isinstance(obs_list, dict):
        return out

    def fill(lst: object, mp: dict[str, StationMaster], with_thresholds: bool) -> None:
        if not isinstance(lst, list):
            return
        for el in lst:
            if not isinstance(el, dict):
                continue
            code = _js_str(el.get("obsFcd"))
            name = el.get("obsNm")
            name = name if isinstance(name, str) else ""
            if not code or not name:
                continue
            lat, lon = _master_coord(el)
            mp[code] = StationMaster(
                name=name,
                thresholds=(
                    RiverThresholds(
                        standby=num_or_null(el.get("rsrvStg")),
                        caution=num_or_null(el.get("warnStg")),
                        refuge=num_or_null(el.get("spclWarnStg")),
                        danger=num_or_null(el.get("dngStg")),
                        flood=num_or_null(el.get("fldStg")),
                    )
                    if with_thresholds
                    else None
                ),
                lat=lat,
                lon=lon,
            )

    fill(obs_list.get("obsStg"), out.stg, True)
    fill(obs_list.get("obsRn"), out.rn, False)
    fill(obs_list.get("obsDam"), out.dam, False)
    return out


@dataclass
class RsysIndex:
    """水系インデックス (水系名と河川名の対応)。"""

    system_name: str
    river_names: dict[int | float, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "systemName": self.system_name,
            "riverNames": [[cd, name] for cd, name in self.river_names.items()],
        }


def parse_rsys_index(data: object) -> RsysIndex:
    """水系インデックス (idx/rsys/rsys) から水系名と河川名の対応を取り出す。"""
    river_names: dict[int | float, str] = {}
    system_name = ""
    if isinstance(data, dict):
        rsys_nm = data.get("rsysNm")
        if isinstance(rsys_nm, str):
            system_name = rsys_nm
        rvr_info = data.get("rvrInfo")
        if isinstance(rvr_info, list):
            for r in rvr_info:
                if not isinstance(r, dict):
                    continue
                cd = num_or_null(r.get("rvrCd"))
                nm = r.get("rvrNm")
                if cd is not None and isinstance(nm, str) and nm:
                    river_names[_num_key(cd)] = nm
    return RsysIndex(system_name=system_name, river_names=river_names)


# ------------------------------------------
# 🏞️ 現在値 (水系別の rsyslist) の変換
# ------------------------------------------
@dataclass
class RsysConvertContext:
    """変換の文脈 (水系インデックスと観測所マスタから解決した名前・基準水位)。"""

    # 🏞️ 水系名 (水系インデックスから解決。未解決なら "")
    system_name: str
    # 🏞️ 河川コード → 河川名
    river_names: dict[int | float, str]
    # 📍 河川コード → 観測所マスタ
    masters: dict[int | float, RiverMaster]


@dataclass
class RsysConvertResult:
    river_drafts: list[RiverDraft] = field(default_factory=list)
    dam_drafts: list[DamDraft] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "riverDrafts": [d.to_dict() for d in self.river_drafts],
            "damDrafts": [d.to_dict() for d in self.dam_drafts],
        }


def _empty_thresholds() -> RiverThresholds:
    """基準水位が全て未設定の形 (マスタ未解決・雨量観測所用)。"""
    return RiverThresholds()


def convert_rsys_tm_list(data: object, ctx: RsysConvertContext) -> RsysConvertResult:
    """1水系分の現在値 JSON を河川・ダムの下書きに変換する。

    マスタが無い河川・観測所はコード由来のフォールバック名と基準
    水位 None で落とさず取り込む (マスタ取得の失敗で観測値を
    捨てないため)。
    """
    result = RsysConvertResult()
    if not isinstance(data, dict):
        return result
    rvr_info = data.get("rvrInfo")
    if not isinstance(rvr_info, list):
        return result
    for rvr in rvr_info:
        if not isinstance(rvr, dict):
            continue
        rvr_cd = num_or_null(rvr.get("rvrCd"))
        if rvr_cd is None:
            continue
        river_name = ctx.river_names.get(_num_key(rvr_cd), f"河川 {_js_number_str(rvr_cd)}")
        master = ctx.masters.get(_num_key(rvr_cd))
        tm_list = rvr.get("tmList")
        if not isinstance(tm_list, dict):
            tm_list = {}

        # 🌊 水位観測所 (tmStg)
        tm_stg = tm_list.get("tmStg")
        for e in tm_stg if isinstance(tm_stg, list) else []:
            if not isinstance(e, dict):
                continue
            code = _js_str(e.get("obsFcd"))
            if not code:
                continue
            m = master.stg.get(code) if master is not None else None
            state = level_state_from_tm(e, m)
            obs_time = e.get("obsTime")
            obs_time = obs_time if isinstance(obs_time, str) else ""
            result.river_drafts.append(
                RiverDraft(
                    kind="river",
                    key=f"river:level:{code}",
                    metric="level",
                    station_code=code,
                    station_name=m.name if m is not None else f"観測所 {code}",
                    river_name=river_name,
                    system_name=ctx.system_name,
                    lat=m.lat if m is not None else None,
                    lon=m.lon if m is not None else None,
                    value=_value_or_null(e.get("stg"), e.get("stgCcd")),
                    rain10m=None,
                    observed_at=obs_time,
                    time=obs_time,
                    level_state=state.level_state,
                    state_severity=state.state_severity,
                    thresholds=(
                        m.thresholds
                        if (m is not None and m.thresholds is not None)
                        else _empty_thresholds()
                    ),
                )
            )

        # 🌧️ 雨量観測所 (tmRn)。現在値は時間雨量 (rnHr) を代表値とし、
        # 10分雨量 (rn10m) も併せて保持する
        tm_rn = tm_list.get("tmRn")
        for e in tm_rn if isinstance(tm_rn, list) else []:
            if not isinstance(e, dict):
                continue
            code = _js_str(e.get("obsFcd"))
            if not code:
                continue
            m = master.rn.get(code) if master is not None else None
            missing = is_missing_code(e.get("rnHrCcd"))
            obs_time = e.get("obsTime")
            obs_time = obs_time if isinstance(obs_time, str) else ""
            result.river_drafts.append(
                RiverDraft(
                    kind="river",
                    key=f"river:rain:{code}",
                    metric="rain",
                    station_code=code,
                    station_name=m.name if m is not None else f"観測所 {code}",
                    river_name=river_name,
                    system_name=ctx.system_name,
                    lat=m.lat if m is not None else None,
                    lon=m.lon if m is not None else None,
                    value=_value_or_null(e.get("rnHr"), e.get("rnHrCcd")),
                    rain10m=_value_or_null(e.get("rn10m"), e.get("rn10mCcd")),
                    observed_at=obs_time,
                    time=obs_time,
                    level_state="欠測" if missing else "平常",
                    state_severity=-1 if missing else 0,
                    thresholds=_empty_thresholds(),
                )
            )

        # 🏞️ ダム (tmDam)。貯水率は有効容量 (storPcntEff) を優先し、
        # 欠測なら利水容量 (storPcntIrr) で代替する
        tm_dam = tm_list.get("tmDam")
        for e in tm_dam if isinstance(tm_dam, list) else []:
            if not isinstance(e, dict):
                continue
            code = _js_str(e.get("obsFcd"))
            if not code:
                continue
            m = master.dam.get(code) if master is not None else None
            outflow = _value_or_null(e.get("allDisch"), e.get("allDischCcd"))
            storage_rate = _value_or_null(e.get("storPcntEff"), e.get("storPcntEffCcd"))
            if storage_rate is None:
                storage_rate = _value_or_null(e.get("storPcntIrr"), e.get("storPcntIrrCcd"))
            obs_time = e.get("obsTime")
            obs_time = obs_time if isinstance(obs_time, str) else ""
            result.dam_drafts.append(
                DamDraft(
                    kind="dam",
                    key=f"dam:{code}",
                    dam_code=code,
                    name=m.name if m is not None else f"ダム {code}",
                    river_name=river_name,
                    system_name=ctx.system_name,
                    lat=m.lat if m is not None else None,
                    lon=m.lon if m is not None else None,
                    storage_level=_value_or_null(e.get("storLvl"), e.get("storLvlCcd")),
                    storage_rate=storage_rate,
                    inflow=_value_or_null(e.get("allSink"), e.get("allSinkCcd")),
                    outflow=outflow,
                    discharging=outflow is not None and outflow > 0,
                    observed_at=obs_time,
                    time=obs_time,
                )
            )
    return result
