# aegis-lib-jma-xml (Python 版) 設計記録 (v0.2.0 追加種別)

v0.2.0 で追加した4種別 — 海上警報 `marine-warning` / 海上予報
`marine-forecast` / 天気予報 `forecast` / 長期見通し `outlook`
— の設計。Node 版 `aegis-lib-jma-xml` の DESIGN.md が判断の正
であり、本書は Python 版固有の事項を補う。ハブへの組み込みは
別段で行う。

## 1. 出典と対応 (Node 版 DESIGN.md §1・§2 と同一)

- 海上系は その他フィード、予報系は 定時フィードに現れるため
  `source.py` に `JMA_XML_OTHER_FEED_URL` /
  `JMA_XML_REGULAR_FEED_URL` を追加した
- フィクスチャは 2026-12-03 11:16–11:20 JST に実フィードから
  取得した実電文15件で、Node 版と同一ファイルを保持する
- 種別・系統・電文コードの対応は Node 版 DESIGN.md §2 の表の
  とおり

## 2. 判断記録 (Node 版と共通の要点)

詳細と根拠は Node 版 DESIGN.md §3 を参照。要点のみ再掲する:

- 全般海上警報の正は **VPZU54** (R08 書式)。VPZU52 は海上
  着氷警報を欠く旧書式 (H29) の並行配信のため対象外
- **VPZU53 は仕様ベース実装で未検証**: 公式仕様 (No.12001) で
  VPZU54 と同一書式系統のため同じ変換器で処理するが、取得
  期間に実電文が無く実検証は未実施
- VPFD61 (早期注意情報・明後日まで) を outlook に含める
- イベントキーは `<kind>:<code>:<office>:<reportDatetime>`。
  VPFD60 / VPFD61 の同官署・同時刻の並行発表でも衝突しない
- **v0.2.2 でキーへ内容由来の識別子を追加** (Node 版 §3.12):
  「官署 + 発表日時」だけのキー (weather-info / tornado /
  record-rain / linear-rain / quake-advisory と、海上・予報系
  4種別) は同官署・同時刻の別電文と衝突するため、末尾へ
  標題+区域 (quake-advisory は電文コード) を追加した。
  tornado は Head 標題を使うため VPHW50 / VPHW51 の統合は
  維持される
- **v0.2.3 で遠地地震に関する情報を quake として追加**
  (Node 版 §3.13): VXSE53 は国内と共通コードのため Head
  標題で遠地だけに絞り、aegis_lib_foreign の `QuakeDraft`
  へ変換する。津波の見通しは ForecastComment の定型文から
  判定し、「若干の海面変動」は `Forecast` (DMDSS と同一の
  規則)。国内の VXSE53 は対象外
- 発表官署は編集官署 (EditorialOffice) を正とする (VPCU51 の
  PublishingOffice は管区気象台)
- 見出し: marine-warning は警報項目から決定的に生成、他の
  3種別は Headline/Text → 標題 (季節予報は Headline/Text を
  持つ)
- 時系列の予報値・確率表 (PossibilityRankOfWarningPart /
  ClimateProbabilityValues / Comparison 等) はイベントへ
  展開しない
- VPZU54 の海域名「低気圧」は低気圧に伴う警報の原文どおり
- 対象外: 天気図 VZSA50 / VZSF50 / VZSF51、火山の海上警報
  VFSV**、英語版 WWJP**

## 3. Python 版固有の事項

- `telegram.py` の `TelegramParts` に `target_date_time` を
  追加した (Node 版の `targetDateTime` と同じ追加のみの変更)。
  aegis-lib-dmdss-py は Stage 4 時点の複製を保持しており、
  本変更は伝播していない (Node 版 DESIGN.md §3.10 と同じ)
- 新種別の型は dataclass で定義し、`to_dict()` が Node 版と
  同一の camelCase 辞書を返す。Node 版の
  `Omit<A2sEventBase, "kind">` に相当する事情 (core の
  EventKind 共用体に新種別が無い) は Python 版では元々
  `kind: str` のため追加の対処は不要だった。core v0.2.0 で
  新種別が共用体へ昇格し、Node 版は v0.2.1 で差し替えを
  解消済み (本パッケージも v0.2.1 で core 依存を >=0.2.0
  へ更新)
- 契約テスト (`tests/test_contract.py`) が、Node 版変換器の
  出力 JSON (`tests/fixtures/expected/`、Node 版リポジトリの
  `gen-expected.mjs` で生成) と `to_dict()` の完全一致を
  新15件についても固定する
- 遠地地震の契約テストでは、`aegis_lib_foreign` の任意
  フィールド `feltText` の表現差 (Node 版は欠落時にキー
  自体が無く、Python 版の `to_dict()` は None で常に出力
  する) を比較から除く。値の意味は同じ「なし」
- テスト数: Python 87件 (v0.2.2 でキー衝突の回帰テスト8件、
  v0.2.3 で遠地地震の7件を追加)。Node 版は75件
