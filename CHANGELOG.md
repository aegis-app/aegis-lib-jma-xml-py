# 変更履歴

## 0.2.3 (2026-12-03)

- 種別 `quake` (遠地地震に関する情報) を追加 (Node 版と同一
  の変更。判断記録は Node 版 DESIGN.md §3.13): VXSE53 を
  候補 (`distant-quake`) として分類し、Head 標題が
  「遠地地震に関する情報」の電文だけを aegis_lib_foreign の
  `QuakeDraft` へ変換する。公開 API に
  `parse_distant_quake_telegram` / `parse_decimal_coordinate` /
  `tsunami_kind_from_comment` と型 `QuakeDraft` / `QuakeEvent`
  を追加
- 依存に aegis-lib-foreign (>=0.1.0、地震の形・津波の語彙)
  と aegis-lib-wolfx (>=0.1.0、P2P 時刻表記) を追加
- 実フィクスチャ3件とフィードフィクスチャ1件を追加し、
  テストは 80件 → 87件 (契約テストは Node 版出力との
  完全一致。`feltText` の表現差は比較から除く)

## 0.2.2 (2026-12-03)

- イベントキーの衝突対策 (Node 版と同一の変更。判断記録は
  Node 版 DESIGN.md §3.12): 対象種別 (weather-info / tornado /
  record-rain / linear-rain / quake-advisory / marine-warning /
  marine-forecast / forecast / outlook) のキー末尾へ、電文の
  内容から決定的に決まる識別子を追加した (標題+対象区域。
  quake-advisory は電文コード)。Node 版変換器の出力との
  完全一致を契約テストで再固定した (expected を再生成)

## 0.2.1 (2026-12-03)

- 依存する aegis-lib-core を >=0.2.0 へ更新 (Node 版と同一の
  変更)。新4種別が core の `EventKind` へ昇格したことに伴う
  版数追随で、Python 版の挙動に変更はない

## 0.2.0 (2026-12-03)

- 種別を4つ追加 (Node 版と同一の設計。根拠は DESIGN.md):
  - `marine-warning` (海上警報): VPZU54 / VPZU53 (全般)・
    VPCU51 (地方)。VPZU52 は旧書式の並行配信のため対象外
  - `marine-forecast` (海上予報): VPCY51
  - `forecast` (天気予報): VPFD51 / VPFG50 / VPFW50
  - `outlook` (長期見通し): VPFD60 / VPFD61 / VPFW60 /
    VPAW51 / VPZK50 / VPCK50 / VPZK70 / VPCK70
- フィード定数を追加: `JMA_XML_REGULAR_FEED_URL` (定時)、
  `JMA_XML_OTHER_FEED_URL` (その他)
- `TelegramParts` に `target_date_time` を追加 (追加のみの変更)
- 実フィクスチャ15件と契約テストの期待値15件を追加し、
  テストは 57件 → 72件

## 0.1.1 (2026-12-03)

- 初版。ハブ (aegis-alert-system) から気象庁防災情報XML 経路
  (9種別) の Python 版を分離し、Node 版とバージョンを揃えて
  v0.1.1 としてタグ付け
