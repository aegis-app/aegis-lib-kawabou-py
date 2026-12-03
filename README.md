# aegis-lib-kawabou (Python 版)

河川・ダム観測値 (国土交通省「川の防災情報」) の取り込みライブラリの
Python 版。Node 版 `aegis-lib-kawabou` の移植で、外部の開発者が
自分のプログラムへ解析処理を組み込めるよう、両言語で同じ挙動を
提供する (二言語方針は `../SPLIT-PLAN.md` 参照)。

- 変換 (`convert`): URL ビルダー・日付パス変換、観測所マスタの
  解釈、水位の状態導出 (欠測コード / 超過レベルコード)、現在値
  (rsyslist) から水位・雨量・ダムの下書きへの変換
- 巡回 (`source`): `fetch_river_snapshot()` が水系を分割巡回し、
  河川・ダムの下書きと水系単位の成功/失敗を返す
  - 分割巡回 (v0.2.0〜): 水系一覧を K 分割 (既定10) し、
    呼び出しごとに1シャードだけを取得、残りは
    `KawabouShardRotation` のキャッシュの前回値で返す。
    戻り値は常に全水系分の統合スナップショット。設計は
    DESIGN.md 参照
  - マスタ類は `KawabouMasterResolver` が日次キャッシュし、
    失敗時はフォールバック + WARN ログ (判断記録 37)。
    現在値 JSON に `rvrInfo` 配列が無い水系は形式変更として
    失敗に数える
- 型 (`types`): `RiverEvent` / `RiverDraft` / `DamEvent` /
  `DamDraft` / `RiverLevelState` / `RiverThresholds`
  (dataclass。属性は snake_case、`to_dict()` が Node 版と同一の
  camelCase 辞書を返す)

依存: `aegis-lib-core` (Python 版。ログ・JSON 取得・数値解釈・
エラー展開)、Python 標準ライブラリのみ (Python 3.11+)

## 使い方 (Python)

```python
from aegis_lib_kawabou import KawabouMasterResolver, KawabouShardRotation, fetch_river_snapshot

resolver = KawabouMasterResolver()
rotation = KawabouShardRotation()  # 既定 K=10
# 60秒ごとに呼ぶと、各水系は約10分に1回新しくなる。resolver と
# rotation は保持して使い回すこと (使い回さないと回転が進まず、
# 毎回シャード0だけになる)
snapshot = fetch_river_snapshot(resolver=resolver, rotation=rotation)
for draft in snapshot.river_drafts:
    print(draft.station_name, draft.value, draft.level_state)
for dam in snapshot.dam_drafts:
    print(dam.name, dam.storage_rate, dam.discharging)
```

変換だけを使う場合 (取得は自前で行う組み込み):

```python
import json
from aegis_lib_kawabou import (
    RsysConvertContext, convert_rsys_tm_list, parse_rsys_index, parse_rvr_master,
)

idx = parse_rsys_index(json.load(open("kawabou-rsys-83030000.json")))
masters = {83030001: parse_rvr_master(json.load(open("kawabou-rvrlist-83030001.json")))}
result = convert_rsys_tm_list(
    json.load(open("kawabou-tm-rsyslist-83030000.json")),
    RsysConvertContext(system_name=idx.system_name, river_names=idx.river_names, masters=masters),
)
print(len(result.river_drafts), len(result.dam_drafts))
```

## 使い方 (Node 版・参考)

```ts
import { KawabouMasterResolver, fetchRiverSnapshot } from "aegis-lib-kawabou";

const resolver = new KawabouMasterResolver();
const snapshot = await fetchRiverSnapshot({ resolver });
for (const draft of snapshot.riverDrafts) {
  console.log(draft.stationName, draft.value, draft.levelState);
}
```

## Node 版との契約 (言語間契約テスト)

- フィクスチャ (川の防災情報の実 JSON、多摩川水系) は Node 版と
  同一のものを同梱する
- `tests/fixtures/expected/` は Node 版の変換器・巡回 (dist
  ビルド) の出力そのもので、Python 版の出力が完全一致することを
  `tests/test_contract.py` で固定している。再生成手順: Node 版
  リポジトリで `npm run build` し、`dist/src/convert.js` の
  `parseRvrMaster` / `parseRsysIndex` / `convertRsysTmList` と
  `dist/src/source.js` の `fetchRiverSnapshot` (フィクスチャを
  返す取得スタブ + `loadRsysCodes([83030000])`) の戻り値を
  JSON 化し、本フォルダへ置く (マスタの対応表は [コード, 値] の
  組のリストとして書き出す)
- 表現差として意図的に残しているもの: 下書きと失敗の並びは
  水系コード順で決定的 (Node 版は取得完了順で不定)、
  `kawabou_date_path` は解釈不能な入力に ValueError を送出する
  (Node 版は Error)。観測所コードの文字列化は JavaScript の
  String() の主要な形 (文字列・整数・真偽値) を再現する。
  本種別は Object.keys の順序に依存しないため、潮位であった
  ようなキー順序の再現は不要だった

## テスト

```sh
python -m unittest discover -s tests   # 18件 (変換7 + 巡回7 + 契約4)
```

ローカル開発では未インストールでも回せるよう、テストが兄弟
リポジトリ `aegis-lib-core-py` の src を自動で参照する。配布時は
`pip install ../aegis-lib-core-py` のように依存を導入すること。
