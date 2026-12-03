# aegis-lib-kawabou (Python 版) 設計記録

河川・ダム観測値 (種別 `river` / `dam`、国土交通省「川の防災情報」)
の取り込みライブラリの Python 版の設計。Node 版
`aegis-lib-kawabou` の移植で、設計判断の正は Node 版の
DESIGN.md にあり、本書はその要約と Python 版固有の表現差を
記録する。

## 1. 分割巡回 (v0.2.0、Node 版 DESIGN.md §2 と同一設計)

- 従来の全水系一括巡回 (約1,665水系・1サイクルあたり同数の
  リクエスト) は上流 API の無応答化を招き、ハブ側の河川
  取り込みが無効化された (ハブ判断記録 2)。恒久対策として
  分割巡回へ改めた。
- 状態の保持役は `KawabouShardRotation`。利用側が
  `KawabouMasterResolver` と同じくポーリングをまたいで保持し、
  `fetch_river_snapshot(rotation=...)` へ渡す。渡さない場合は
  毎回コールドスタート (シャード0のみ取得) になる。
- シャード分割は水系コード昇順の位置によるラウンドロビン
  (位置 % K)。K の既定は 10。K=1 は従来の全件巡回と等価。
- 戻り値は常にキャッシュ全体の統合スナップショット
  (水系コード順)。取得成功した水系はキャッシュを置き換え、
  失敗した水系は前回値が残る。マスタ一覧から消えた水系は
  キャッシュからも落とす。
- `RiverSnapshot` の意味: `fetched_systems` は今回の呼び出しで
  成功した水系数 (シャード内)。追加フィールド `shard_index` /
  `shard_count` / `cached_systems` (充足度) は Node 版と同一で、
  `to_dict()` の契約テストで Node 版出力との一致を固定する。
- リクエスト数: K=10 で1回の呼び出し ≈ 167件 + 観測時刻1件
  (マスタ類は日次キャッシュ)。利用側は間隔を60秒程度にし、
  各水系の鮮度を約10分に保つ。

## 2. Python 版の表現差

- 同期 API のため巡回の並行はスレッドプールで行う。キャッシュ
  への反映 (`rotation.store`) はメインスレッドでシャードの
  順序どおりに行い、競合しない。
- 属性は snake_case、辞書化は `to_dict()` で Node 版と同一の
  camelCase を返す (SPLIT-PLAN §7)。
- 依存は aegis-lib-core (Python 版) と標準ライブラリのみ。

## 3. ハブ再有効化の際に必要なこと

Node 版 DESIGN.md §5 と同じ (ピン上げ、rotation の保持、
`A2S_RIVER_INTERVAL_MS` の見直し、ハブ側の判断記録)。
