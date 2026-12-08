# aegis-lib-jma-xml (Python 版)

気象庁防災情報XML 経路の取り込みライブラリの Python 版。
Node 版 `aegis-lib-jma-xml` の移植で、外部の開発者が自分の
プログラムへ解析処理を組み込めるよう、両言語で同じ挙動を
提供する (二言語方針は `https://github.com/aegis-app/aegis-lib-core/blob/main/SPLIT-PLAN.md` 参照)。

対象は Atom フィード (随時 / 地震火山 / 定時 / その他) 経由の
14種別:
warning (VPWW53) / flood (VXKO50〜89) / sediment (VXWW50) /
tornado (VPHW50・51) / record-rain (VPOA50) / linear-rain・
weather-info (VPZJ50・VPCJ50・VPFJ50 と早期天候情報。定常の
気象解説情報は意図的に対象外) / volcano (VFVO**) /
quake-advisory (VYSE50・51・52・60) / quake (遠地地震に
関する情報。VXSE53 のうち Head 標題で判別するもの。国内の
VXSE53 は対象外) / marine-warning
(VPZU54・VPZU53・VPCU51。VPZU52 は対象外) / marine-forecast
(VPCY51) / forecast (VPFD51・VPFG50・VPFW50) / outlook
(VPFD60・VPFD61・VPFW60・VPAW51・VPZK50・VPCK50・VPZK70・
VPCK70)。海上系はその他フィード、予報系は定時フィードに
現れる。v0.2.0 の追加種別の設計判断は `DESIGN.md` 参照。

- 変換 (`convert`): フィード entry の分類と電文ごとの変換器。
  完全集合型の sediment / warning は「有効集合の下書き +
  スコープ」を返す。解釈できないフィード・電文は例外・None
  として表に出す (判断記録 37 の構造の番人)
- 巡回 (`source`): `JmaXmlSource` がフィード取得と既読管理
  (ファイル永続化つき) を担う。既読化は変換の後 (判断記録
  37) で、変換できない電文は failures に残して次回再試行
  する。警報の初期スナップショット
  (`poll_latest_warning_snapshot`) つき
- 電文共通部 (`telegram`): Control / Head / Body への分解
  (`parse_telegram_parts`)。**本パッケージが正** (SPLIT-PLAN
  §6)。aegis-lib-dmdss-py は Stage 4 時点の複製を保持する
- 警報共通表 (`tables`): 官署コード表 (全58官署)・警報
  コード表・重要度
- 型 (`types`): 13種別の dataclass。属性は snake_case、
  `to_dict()` が Node 版と同一の camelCase 辞書を返す。
  quake の形は aegis_lib_foreign が正のため定義せず、同
  パッケージの `QuakeDraft` をそのまま使う (v0.2.3)

依存: `aegis-lib-core` (Python 版。汎用 XML パーサ・取得) /
`aegis-lib-foreign` (地震の形・津波の語彙) / `aegis-lib-wolfx`
(P2P 時刻表記)、Python 標準ライブラリ (Python 3.11+)

📌 Node 版との表現差 (再現しないもの):
- 警報の初期スナップショットは Node 版が並行取得 (既定8
  並行) するのに対し、Python 版は直列に取得する。得られる
  下書き・官署・失敗の集合は同一だが、下書きの並び順は
  Node 版 (完了順) と一致しないことがある
- 文字列の照合 (警報種別の名称順など) はコードポイント順。
  Node 版の UTF-16 コード単位順と BMP の範囲では一致する

## 使い方 (Python)

```python
from aegis_lib_jma_xml import JmaXmlSource, JMA_XML_EXTRA_FEED_URL

source = JmaXmlSource(seen_file_path="data/jma-xml-seen.json")
result = source.poll_feed(JMA_XML_EXTRA_FEED_URL)
for draft in result.drafts:
    print(draft.kind, draft.key)
```

変換だけを使う場合 (取得は自前で行う組み込み):

```python
from aegis_lib_jma_xml import parse_warning_telegram

w = parse_warning_telegram(open("vpww53.xml", encoding="utf-8").read(), "130000")
if w is not None:
    for draft in w.drafts:
        print(draft.area_name, draft.max_severity)
```

## 使い方 (Node 版・参考)

```ts
import { JmaXmlSource, JMA_XML_EXTRA_FEED_URL } from "aegis-lib-jma-xml";

const source = new JmaXmlSource({ seenFilePath: "data/jma-xml-seen.json" });
const result = await source.pollFeed(JMA_XML_EXTRA_FEED_URL);
```

## Node 版との契約 (言語間契約テスト)

`tests/test_contract.py` が、Node 版の変換器を実フィクスチャへ
通した出力 (`tests/fixtures/expected/*.json`) と Python 版の
`to_dict()` の完全一致を固定する。期待値の再生成は Node 版
リポジトリで変換器をビルドし、各フィクスチャを変換して戻り値を
JSON 化する (Node 版リポジトリの `gen-expected.mjs` がその手順)。

## テスト

```sh
python -m unittest discover -s tests   # 87件 (鏡像 + 契約)
```
