"""aegis-lib-kawabou (Python 版): 川の防災情報 (河川・ダム) の取り込みライブラリ。

Node 版 aegis-lib-kawabou の Python 移植。公開 API は Node 版の
index.ts (types / convert / source の全公開) と揃え、同一
フィクスチャに対する出力の一致を契約テストで固定している。
"""

from .convert import (
    KAWABOU_FILES_BASE,
    KAWABOU_PREF_CODES,
    KAWABOU_SYSTEM_BASE,
    LevelStateResult,
    RiverMaster,
    RsysConvertContext,
    RsysConvertResult,
    RsysIndex,
    StationMaster,
    build_pref_rsys_index_url,
    build_rsys_index_url,
    build_rsys_tm_list_url,
    build_rvr_master_url,
    build_tm_crnt_time_url,
    convert_rsys_tm_list,
    is_missing_code,
    kawabou_date_path,
    level_state_from_tm,
    parse_rsys_index,
    parse_rvr_master,
)
from .source import (
    KawabouMasterResolver,
    KawabouShardRotation,
    KawabouSourceError,
    RiverSnapshot,
    RiverSystemFailure,
    fetch_river_snapshot,
)
from .types import (
    DamDraft,
    DamEvent,
    RiverDraft,
    RiverEvent,
    RiverLevelState,
    RiverThresholds,
)

__all__ = [
    "KAWABOU_FILES_BASE",
    "KAWABOU_PREF_CODES",
    "KAWABOU_SYSTEM_BASE",
    "DamDraft",
    "DamEvent",
    "KawabouMasterResolver",
    "KawabouShardRotation",
    "KawabouSourceError",
    "LevelStateResult",
    "RiverDraft",
    "RiverEvent",
    "RiverLevelState",
    "RiverMaster",
    "RiverSnapshot",
    "RiverSystemFailure",
    "RiverThresholds",
    "RsysConvertContext",
    "RsysConvertResult",
    "RsysIndex",
    "StationMaster",
    "build_pref_rsys_index_url",
    "build_rsys_index_url",
    "build_rsys_tm_list_url",
    "build_rvr_master_url",
    "build_tm_crnt_time_url",
    "convert_rsys_tm_list",
    "fetch_river_snapshot",
    "is_missing_code",
    "kawabou_date_path",
    "level_state_from_tm",
    "parse_rsys_index",
    "parse_rvr_master",
]

__version__ = "0.2.0"
