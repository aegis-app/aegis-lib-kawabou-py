"""国土交通省「川の防災情報」観測値 (水位・雨量・ダム) の取り込み (Python 版)。

Node 版 aegis-lib-kawabou の source.ts の移植。川の防災情報
(https://www.river.go.jp/) のサイト内部 JSON を使う。公式 API
ではないため、取得間隔は元データの10分粒度に合わせ、過剰な
ポーリングをしない。値は速報値 (未精査) で異常値を含み得る。
出典: 国土交通省 川の防災情報。変換は convert が担い、本
モジュールはマスタ類のキャッシュ (状態持ちの解決器) と全国
巡回の取得を行う。

📌 Node 版との表現差:
- 同期 API のため巡回の並行はスレッドプールで行い、下書きと
  失敗は水系コード順で決定的に返す (Node 版は取得完了順で不定。
  集合としては同一)
- 速度制限 (system_delay_ms) は各ワーカーが処理の最後に空ける
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from aegis_lib_core import describe_error
from aegis_lib_core import fetch_json as _core_fetch_json
from aegis_lib_core import log_warn, num_or_null

from .convert import (
    KAWABOU_PREF_CODES,
    RiverMaster,
    RsysConvertContext,
    RsysIndex,
    build_pref_rsys_index_url,
    build_rsys_index_url,
    build_rsys_tm_list_url,
    build_rvr_master_url,
    build_tm_crnt_time_url,
    convert_rsys_tm_list,
    kawabou_date_path,
    parse_rsys_index,
    parse_rvr_master,
)
from .types import DamDraft, RiverDraft

FetchJson = Callable[[str], object]

# 🔄 マスタ類 (水系一覧・河川一覧・観測所マスタ) の再取得間隔 (日次)
MASTER_REFRESH_MS = 24 * 60 * 60 * 1000


def _fetch_json_default(url: str) -> object:
    """共有基盤 (aegis-lib-core) の fetch_json を使う。

    User-Agent + 15秒タイムアウト。エラーメッセージの名乗りは
    「川の防災情報」で Node 版と従来どおり。
    """
    return _core_fetch_json(url, label="川の防災情報")


class KawabouSourceError(Exception):
    """巡回全体の前提が崩れた失敗 (水系一覧が取れない等)。

    Node 版が例外で全体を見送る作法に合わせ、呼び出し側は前回
    状態を保持すること。
    """


def _num_key(n: float) -> int | float:
    """辞書キー用の数値正規化 (整数値は int にする)。"""
    return int(n) if float(n).is_integer() else n


class KawabouMasterResolver:
    """マスタ類のキャッシュ (日次更新)。

    📌 水系一覧・水系インデックス・観測所マスタは変化が稀なため
    日次でキャッシュする。取得に失敗した場合は例外にせず
    キャッシュ (無ければ空) の結果を返し、観測値の取り込み自体は
    続ける (名前はフォールバック表示になる)。ただし失敗は WARN
    ログに残す (判断記録 37)。失敗分はキャッシュ時刻を進めない
    ため、次回ポーリングで再試行される。
    """

    def __init__(
        self,
        fetch_json: FetchJson | None = None,
        ttl_ms: float = MASTER_REFRESH_MS,
        now_ms: Callable[[], float] | None = None,
    ):
        self._ttl_ms = ttl_ms
        self._fetch_json: FetchJson = fetch_json if fetch_json is not None else _fetch_json_default
        self._now_ms: Callable[[], float] = now_ms or (lambda: time.time() * 1000)
        # 🏞️ 全国の水系コード一覧とその取得時刻
        self._rsys_codes: list[int | float] = []
        self._rsys_codes_at = 0.0
        # 🏞️ 水系コード → 水系インデックスのキャッシュ
        self._rsys_index: dict[int | float, tuple[float, RsysIndex]] = {}
        # 📍 河川コード → 観測所マスタのキャッシュ
        self._river_masters: dict[int | float, tuple[float, RiverMaster]] = {}

    # 📥 テスト用: 水系コード一覧を直接差し替える
    def load_rsys_codes(self, codes: list[int | float]) -> None:
        self._rsys_codes = list(codes)
        self._rsys_codes_at = self._now_ms()

    # 📥 テスト用: 水系インデックスと観測所マスタを直接差し替える
    def load_rsys_index(self, rsys_code: int | float, data: object) -> None:
        self._rsys_index[_num_key(float(rsys_code))] = (self._now_ms(), parse_rsys_index(data))

    def load_river_master(self, river_code: int | float, data: object) -> None:
        self._river_masters[_num_key(float(river_code))] = (self._now_ms(), parse_rvr_master(data))

    def ensure_rsys_codes(self, concurrency: int = 8) -> list[int | float]:
        """全国の水系コード一覧 (都道府県別インデックスを集約し重複排除)。"""
        if self._rsys_codes and self._now_ms() - self._rsys_codes_at < self._ttl_ms:
            return self._rsys_codes

        def work(pref: int) -> tuple[set[int | float], bool]:
            try:
                data = self._fetch_json(build_pref_rsys_index_url(pref))
                lst = data.get("rsysInfo") if isinstance(data, dict) else None
                # 🛡️ rsysInfo が配列でない応答は形式変更として失敗に
                # 数える (判断記録 37。その県の水系を無言で落とさないため)
                if not isinstance(lst, list):
                    return set(), True
                codes: set[int | float] = set()
                for r in lst:
                    cd = num_or_null(r.get("rsysCd")) if isinstance(r, dict) else None
                    if cd is not None:
                        codes.add(_num_key(cd))
                return codes, False
            except Exception:  # noqa: BLE001 (1県の失敗で全体を止めない)
                return set(), True

        found: set[int | float] = set()
        failures = 0
        workers = max(1, min(concurrency, len(KAWABOU_PREF_CODES)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for codes, failed in pool.map(work, KAWABOU_PREF_CODES):
                found |= codes
                if failed:
                    failures += 1
        if failures > 0:
            log_warn(
                f"川の防災情報: 水系一覧の取得で {failures} 県分が失敗しました "
                "(取れた分で巡回し、失敗分は次回再試行します)",
                "kawabou",
            )
        if found:
            self._rsys_codes = sorted(found)
            self._rsys_codes_at = self._now_ms()
        return self._rsys_codes

    def ensure_rsys_index(self, rsys_code: int | float) -> RsysIndex:
        """水系インデックス (水系名・河川名) を引く。失敗時はキャッシュ
        (無ければ空) へフォールバックするが、無言にはしない (判断記録 37)。
        """
        key = _num_key(float(rsys_code))
        cached = self._rsys_index.get(key)
        if cached is not None and self._now_ms() - cached[0] < self._ttl_ms:
            return cached[1]
        try:
            value = parse_rsys_index(self._fetch_json(build_rsys_index_url(key)))
            self._rsys_index[key] = (self._now_ms(), value)
            return value
        except Exception as err:  # noqa: BLE001 (フォールバックが作法)
            log_warn(
                f"川の防災情報: 水系インデックス (水系 {key}) の取得に失敗しました "
                f"({'キャッシュ' if cached is not None else '空'}へフォールバックします): "
                f"{describe_error(err)}",
                "kawabou",
            )
            return cached[1] if cached is not None else RsysIndex(system_name="", river_names={})

    def ensure_river_master(self, river_code: int | float) -> RiverMaster:
        """観測所マスタ (河川別) を引く。失敗時はキャッシュ (無ければ空)
        へフォールバックするが、無言にはしない (判断記録 37)。
        """
        key = _num_key(float(river_code))
        cached = self._river_masters.get(key)
        if cached is not None and self._now_ms() - cached[0] < self._ttl_ms:
            return cached[1]
        try:
            value = parse_rvr_master(self._fetch_json(build_rvr_master_url(key)))
            self._river_masters[key] = (self._now_ms(), value)
            return value
        except Exception as err:  # noqa: BLE001 (フォールバックが作法)
            log_warn(
                f"川の防災情報: 観測所マスタ (河川 {key}) の取得に失敗しました "
                f"({'キャッシュ' if cached is not None else '空'}へフォールバックします): "
                f"{describe_error(err)}",
                "kawabou",
            )
            return cached[1] if cached is not None else RiverMaster()


@dataclass
class RiverSystemFailure:
    """取得に失敗した水系と理由 (その水系は前回状態を保持する)。"""

    rsys_code: int | float
    message: str

    def to_dict(self) -> dict:
        return {"rsysCode": self.rsys_code, "message": self.message}


@dataclass
class RiverSnapshot:
    """河川スナップショット (利用側が遷移判定つきでストアへ流す形)。"""

    river_drafts: list[RiverDraft] = field(default_factory=list)
    dam_drafts: list[DamDraft] = field(default_factory=list)
    # ✅ 現在値の取得に成功した水系の数
    fetched_systems: int = 0
    # ❌ 取得に失敗した水系と理由
    failures: list[RiverSystemFailure] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "riverDrafts": [d.to_dict() for d in self.river_drafts],
            "damDrafts": [d.to_dict() for d in self.dam_drafts],
            "fetchedSystems": self.fetched_systems,
            "failures": [f.to_dict() for f in self.failures],
        }


def fetch_river_snapshot(
    fetch_json: FetchJson | None = None,
    resolver: KawabouMasterResolver | None = None,
    concurrency: int = 8,
    system_delay_ms: int = 0,
) -> RiverSnapshot:
    """現在観測時刻 → 水系一覧 → 水系ごとの現在値、の順に取得し、
    観測所マスタで名前・基準水位を補って下書きへ変換する。1水系の
    失敗はその水系だけを failures に記録し、全体は止めない。
    """
    fetch = fetch_json if fetch_json is not None else _fetch_json_default
    resolver = resolver if resolver is not None else KawabouMasterResolver(fetch_json=fetch)
    concurrency = max(1, int(concurrency))
    system_delay_ms = max(0, int(system_delay_ms))

    crnt = fetch(build_tm_crnt_time_url())
    obs_time = crnt.get("crntObsTime") if isinstance(crnt, dict) else None
    date_path = kawabou_date_path(obs_time if isinstance(obs_time, str) else "")
    rsys_codes = resolver.ensure_rsys_codes(concurrency)
    if not rsys_codes:
        raise KawabouSourceError("水系一覧を取得できませんでした")

    def work(rsys_code: int | float) -> tuple[object | None, RiverSystemFailure | None]:
        try:
            tm = fetch(build_rsys_tm_list_url(date_path, _num_key(float(rsys_code))))
            # 🛡️ 構造の番人 (判断記録 37): 現在値 JSON に rvrInfo 配列が
            # 無い場合は形式変更としてその水系を失敗に数える (取得完了
            # 扱いで fetchedSystems に数え、遷移を取りこぼしたまま成功
            # 表示にしないため)
            if not isinstance(tm, dict) or not isinstance(tm.get("rvrInfo"), list):
                raise KawabouSourceError("現在値 JSON に rvrInfo 配列がありません (形式変更の疑い)")
            idx = resolver.ensure_rsys_index(rsys_code)
            # 📍 現在値に現れた河川のマスタだけを引く (マスタが無い河川は
            # フォールバック名で取り込むため、失敗してもここでは落とさない)
            masters: dict[int | float, RiverMaster] = {}
            for r in tm["rvrInfo"]:
                cd = num_or_null(r.get("rvrCd")) if isinstance(r, dict) else None
                if cd is not None:
                    key = _num_key(cd)
                    if key not in masters:
                        masters[key] = resolver.ensure_river_master(key)
            converted = convert_rsys_tm_list(
                tm,
                RsysConvertContext(
                    system_name=idx.system_name,
                    river_names=idx.river_names,
                    masters=masters,
                ),
            )
            return converted, None
        except Exception as err:  # noqa: BLE001 (水系単位で失敗を分離する作法)
            return None, RiverSystemFailure(rsys_code=rsys_code, message=str(err))
        finally:
            # ⏱️ 速度制限: 1水系ごとに間隔を空け、巡回の負荷を時間方向へ分散する
            if system_delay_ms > 0:
                time.sleep(system_delay_ms / 1000)

    snapshot = RiverSnapshot()
    workers = max(1, min(concurrency, len(rsys_codes)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for converted, failure in pool.map(work, rsys_codes):
            if converted is not None:
                snapshot.river_drafts.extend(converted.river_drafts)
                snapshot.dam_drafts.extend(converted.dam_drafts)
                snapshot.fetched_systems += 1
            if failure is not None:
                snapshot.failures.append(failure)
    return snapshot
