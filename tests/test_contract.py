"""契約テスト: Node 版 aegis-lib-jma-xml との出力一致 (言語間契約)。

tests/fixtures/expected/ は Node 版 (dist ビルド) の変換器を実
フィクスチャへ通して得た出力そのもの。Python 版の出力
(to_dict() の辞書) がこれと完全一致することを固定する。
期待値の再生成は Node 版リポジトリで変換器をビルドし、各
フィクスチャを変換して戻り値を JSON 化する (手順は README 参照)。

📌 表現差の扱い:
- フィールド名は Node 版と同じ camelCase (to_dict が変換する)
- 数値は IEEE 754 倍精度で両言語とも同一に往復する。整数値は
  Python では int / float の違いがあっても == で一致する
- 配列の並びは文書順・挿入順とも両言語で一致させる (警報の
  種別は Node 版と同じく重要度降順 → 名称順に整列済み)
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_jma_xml import (
    parse_distant_quake_telegram,
    parse_feed_entries,
    parse_flood_telegram,
    parse_forecast_telegram,
    parse_linear_rain_telegram,
    parse_marine_forecast_telegram,
    parse_marine_warning_telegram,
    parse_outlook_telegram,
    parse_quake_advisory_telegram,
    parse_record_rain_telegram,
    parse_sediment_telegram,
    parse_tornado_telegram,
    parse_volcano_telegram,
    parse_warning_telegram,
    parse_weather_info_telegram,
)

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = FIXTURES / "expected"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def load_expected(name: str):
    return json.loads((EXPECTED / name).read_text(encoding="utf-8"))


class NodeContractTest(unittest.TestCase):
    def test_フィードentryがnode版と完全一致する(self):
        entries = parse_feed_entries(fixture_text("jma-xml-feed.xml"))
        self.assertEqual([e.to_dict() for e in entries], load_expected("feed-entries.json"))

    def test_洪水がnode版と完全一致する(self):
        d = parse_flood_telegram(fixture_text("jma-xml-vxko-flood.xml"))
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.to_dict(), load_expected("flood.json"))

    def test_土砂がnode版と完全一致する(self):
        s = parse_sediment_telegram(fixture_text("jma-xml-vxww50-sediment.xml"))
        self.assertIsNotNone(s)
        assert s is not None
        self.assertEqual(s.to_dict(), load_expected("sediment.json"))
        r = parse_sediment_telegram(fixture_text("jma-xml-vxww50-sediment-release.xml"))
        self.assertIsNotNone(r)
        assert r is not None
        self.assertEqual(r.to_dict(), load_expected("sediment-release.json"))

    def test_警報がnode版と完全一致する(self):
        cases = [
            ("jma-xml-vpww53-warning-ibaraki.xml", "080000", "warning-ibaraki.json"),
            ("jma-xml-vpww53-warning-akita.xml", "050000", "warning-akita.json"),
            ("jma-xml-vpww53-warning-release.xml", "013000", "warning-release.json"),
            ("jma-xml-vpww53-warning-ishikawa.xml", "170000", "warning-ishikawa.json"),
            ("jma-xml-vpww53-warning-allclear.xml", "013000", "warning-allclear.json"),
            ("jma-xml-vpww53-warning-muroran.xml", "015000", "warning-muroran.json"),
        ]
        for fixture_name, office, expected_name in cases:
            with self.subTest(fixture=fixture_name):
                w = parse_warning_telegram(fixture_text(fixture_name), office)
                self.assertIsNotNone(w)
                assert w is not None
                self.assertEqual(w.to_dict(), load_expected(expected_name))

    def test_竜巻がnode版と完全一致する(self):
        d50 = parse_tornado_telegram(fixture_text("jma-xml-vphw50-tornado.xml"), "VPHW50")
        self.assertIsNotNone(d50)
        assert d50 is not None
        self.assertEqual(d50.to_dict(), load_expected("tornado-50.json"))
        d51 = parse_tornado_telegram(fixture_text("jma-xml-vphw51-tornado.xml"), "VPHW51")
        self.assertIsNotNone(d51)
        assert d51 is not None
        self.assertEqual(d51.to_dict(), load_expected("tornado-51.json"))

    def test_記録的短時間大雨がnode版と完全一致する(self):
        d = parse_record_rain_telegram(fixture_text("jma-xml-vpoa50-record-rain.xml"))
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.to_dict(), load_expected("record-rain.json"))

    def test_線状降水帯がnode版と完全一致する(self):
        d = parse_linear_rain_telegram(fixture_text("jma-xml-vpfj50-linear-rain.xml"))
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.to_dict(), load_expected("linear-rain.json"))

    def test_気象情報がnode版と完全一致する(self):
        cases = [
            ("jma-xml-vpfj50-weather-heavy-rain.xml", "weather-heavy-rain.json"),
            ("jma-xml-vpfj50-weather-heavy-snow.xml", "weather-heavy-snow.json"),
            ("jma-xml-vpfj50-weather-typhoon.xml", "weather-typhoon.json"),
        ]
        for fixture_name, expected_name in cases:
            with self.subTest(fixture=fixture_name):
                d = parse_weather_info_telegram(fixture_text(fixture_name))
                self.assertIsNotNone(d)
                assert d is not None
                self.assertEqual(d.to_dict(), load_expected(expected_name))

    def test_地震解説情報がnode版と完全一致する(self):
        d = parse_quake_advisory_telegram(
            fixture_text("jma-xml-vyse50-quake-advisory.xml"), "VYSE50"
        )
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.to_dict(), load_expected("quake-advisory.json"))

    def test_火山がnode版と完全一致する(self):
        cases = [
            ("jma-xml-vfvo51-volcano.xml", "VFVO51", "volcano-51.json"),
            ("jma-xml-vfvo52-volcano.xml", "VFVO52", "volcano-52.json"),
            ("jma-xml-vfvo53-volcano.xml", "VFVO53", "volcano-53.json"),
            ("jma-xml-vfvo60-volcano.xml", "VFVO60", "volcano-60.json"),
        ]
        for fixture_name, code, expected_name in cases:
            with self.subTest(fixture=fixture_name):
                d = parse_volcano_telegram(fixture_text(fixture_name), code)
                self.assertIsNotNone(d)
                assert d is not None
                self.assertEqual(d.to_dict(), load_expected(expected_name))

    # 🚢🌤️ v0.2.0 の新4種別 (実フィクスチャ15件)。期待値は
    # Node 版変換器の出力 (gen-expected.mjs で生成)
    def test_new_kinds(self) -> None:
        cases = [
            ("jma-xml-vpzu54-marine-warning.xml", "VPZU54", "marine-warning-vpzu54.json", parse_marine_warning_telegram),
            ("jma-xml-vpcu51-marine-warning-nagasaki.xml", "VPCU51", "marine-warning-vpcu51-nagasaki.json", parse_marine_warning_telegram),
            ("jma-xml-vpcu51-marine-warning-okinawa.xml", "VPCU51", "marine-warning-vpcu51-okinawa.json", parse_marine_warning_telegram),
            ("jma-xml-vpcy51-marine-forecast.xml", "VPCY51", "marine-forecast.json", parse_marine_forecast_telegram),
            ("jma-xml-vpfd51-forecast.xml", "VPFD51", "forecast-daily.json", parse_forecast_telegram),
            ("jma-xml-vpfg50-forecast-overview.xml", "VPFG50", "forecast-overview.json", parse_forecast_telegram),
            ("jma-xml-vpfw50-forecast-weekly.xml", "VPFW50", "forecast-weekly.json", parse_forecast_telegram),
            ("jma-xml-vpfd60-outlook-possibility.xml", "VPFD60", "outlook-possibility-fd60.json", parse_outlook_telegram),
            ("jma-xml-vpfd61-outlook-possibility.xml", "VPFD61", "outlook-possibility-fd61.json", parse_outlook_telegram),
            ("jma-xml-vpfw60-outlook-possibility.xml", "VPFW60", "outlook-possibility-fw60.json", parse_outlook_telegram),
            ("jma-xml-vpaw51-outlook-early-weather.xml", "VPAW51", "outlook-early-weather.json", parse_outlook_telegram),
            ("jma-xml-vpzk50-outlook-seasonal.xml", "VPZK50", "outlook-seasonal-zk50.json", parse_outlook_telegram),
            ("jma-xml-vpck50-outlook-seasonal.xml", "VPCK50", "outlook-seasonal-ck50.json", parse_outlook_telegram),
            ("jma-xml-vpzk70-outlook-2week.xml", "VPZK70", "outlook-2week-zk70.json", parse_outlook_telegram),
            ("jma-xml-vpck70-outlook-2week.xml", "VPCK70", "outlook-2week-ck70.json", parse_outlook_telegram),
        ]
        for fixture_name, code, expected_name, fn in cases:
            with self.subTest(fixture=fixture_name):
                d = fn(fixture_text(fixture_name), code)
                self.assertIsNotNone(d)
                assert d is not None
                self.assertEqual(d.to_dict(), load_expected(expected_name))

    # 🌍 遠地地震に関する情報 (v0.2.3)。期待値は Node 版変換器の
    # 出力 (gen-expected.mjs で生成)
    def test_遠地地震がnode版と完全一致する(self):
        cases = [
            ("jma-xml-vxse53-distant-quake-1.xml", "distant-quake-1.json"),
            ("jma-xml-vxse53-distant-quake-2.xml", "distant-quake-2.json"),
        ]
        for fixture_name, expected_name in cases:
            with self.subTest(fixture=fixture_name):
                d = parse_distant_quake_telegram(fixture_text(fixture_name))
                self.assertIsNotNone(d)
                assert d is not None
                got = d.to_dict()
                # 📌 feltText は aegis_lib_foreign の任意フィールド:
                # Node 版では欠落 (undefined) のときキー自体が無く、
                # Python 版の to_dict は None で常に出力する表現差が
                # あるため、比較からは除く (値の意味は同じ「なし」)
                got.pop("feltText", None)
                self.assertEqual(got, load_expected(expected_name))


if __name__ == "__main__":
    unittest.main()
