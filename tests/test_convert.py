"""変換器の単体テスト (Node 版 tests/convert.test.ts の鏡像)。

フィクスチャの出典は Node 版と同じ (実電文と、実物が無かった
種別については気象庁の公開フォーマット仕様に基づく代替
フィクスチャ)。ストア統合の検証はハブ側に残る (SPLIT-PLAN §5)。
"""

import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_jma_xml import (
    MarineWarningEntry,
    classify_data_code,
    extract_office_code,
    flood_severity,
    forecast_category_of,
    key_discriminator,
    key_segment,
    marine_warning_category_of,
    marine_warning_headline,
    outlook_category_of,
    parse_ashfall_polygon,
    parse_decimal_coordinate,
    parse_distant_quake_telegram,
    parse_feed_entries,
    parse_flood_telegram,
    parse_forecast_telegram,
    parse_iso6709_coordinate,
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
    quake_advisory_category_of,
    tsunami_kind_from_comment,
    volcano_category,
    weather_info_category,
)

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FeedAndClassificationTest(unittest.TestCase):
    def test_実entryからidとurlとコードを抽出する(self):
        entries = parse_feed_entries(fixture("jma-xml-feed.xml"))
        self.assertEqual(len(entries), 6)
        self.assertEqual(
            [e.code for e in entries],
            ["VXWW50", "VPHW50", "VPHW51", "VFVO53", "VPFJ50", "VPWW53"],
        )
        self.assertTrue(all(e.id == e.url for e in entries))

    def test_フィードでない応答は例外になる(self):
        # 🛡️ 解釈できないフィードが「新規0件の正常」に化けるのを防ぐ (判断記録 37)
        for bad in ("<html><body>error</body></html>", "", "<Report/>"):
            with self.assertRaises(ValueError):
                parse_feed_entries(bad)

    def test_対象コードだけが分類される(self):
        cases = {
            "VXKO50": "flood", "VXKO89": "flood", "VXKO90": None, "VXKO49": None,
            "VXWW50": "sediment", "VPHW50": "tornado", "VPHW51": "tornado",
            "VPOA50": "record-rain",
            "VPZJ50": "linear-rain-candidate", "VPCJ50": "linear-rain-candidate",
            "VPFJ50": "linear-rain-candidate",
            "VFVO50": "volcano", "VFVO56": "volcano", "VFVO60": "volcano",
            "VPWW53": "warning", "VPWW54": None, "VPWW55": None, "VPWW61": None,
            # 🌍 VXSE53 は遠地地震に関する情報の候補として分類する
            # (国内と共通コードのため、変換は Head 標題で遠地だけに絞る)
            "VXSE53": "distant-quake",
            "VYSE50": "quake-advisory", "VYSE51": "quake-advisory",
            "VYSE52": "quake-advisory", "VYSE60": "quake-advisory", "VYSE53": None,
            "VPZI50": "linear-rain-candidate", "VPCI50": "linear-rain-candidate",
            "VPFI50": "linear-rain-candidate",
            # 🚢🌤️ v0.2.0 の新4種別。VPZU52 は旧書式の並行配信
            # のため対象外 (VPZU54 が正)
            "VPZU54": "marine-warning", "VPZU53": "marine-warning",
            "VPCU51": "marine-warning", "VPZU52": None,
            "VPCY51": "marine-forecast",
            "VPFD51": "forecast", "VPFG50": "forecast", "VPFW50": "forecast",
            "VPFD60": "outlook", "VPFD61": "outlook", "VPFW60": "outlook",
            "VPAW51": "outlook", "VPZK50": "outlook", "VPCK50": "outlook",
            "VPZK70": "outlook", "VPCK70": "outlook",
            "": None,
        }
        for code, expected in cases.items():
            self.assertEqual(classify_data_code(code), expected, code)


class FloodTest(unittest.TestCase):
    def test_種別と河川と区域と観測所水位を変換する(self):
        d = parse_flood_telegram(fixture("jma-xml-vxko-flood.xml"))
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.key, "flood:下館河川事務所 水戸地方気象台:小貝川:小貝川")
        self.assertEqual(d.river, "小貝川")
        self.assertEqual(d.area, "小貝川")
        self.assertEqual(d.category, "氾濫警戒情報")
        self.assertEqual(d.category_code, "30")
        self.assertEqual(d.severity, 3)
        self.assertFalse(d.cancelled)
        self.assertEqual(d.time, "2026-08-29T09:10:00+09:00")
        self.assertEqual(d.title, "小貝川氾濫警戒情報")
        self.assertIn("氾濫危険水位", d.headline)
        self.assertIn("警戒レベル３相当", d.text)
        self.assertEqual(
            [s.to_dict() for s in d.stations],
            [{"name": "三谷", "waterLevel": "4.20", "condition": "上昇"}],
        )

    def test_解除電文はcancelledで重要度はコード表から決まる(self):
        released = (
            fixture("jma-xml-vxko-flood.xml")
            .replace("氾濫警戒情報", "氾濫注意情報解除")
            .replace("<Code>30</Code>", "<Code>10</Code>")
        )
        d = parse_flood_telegram(released)
        self.assertIsNotNone(d)
        assert d is not None
        self.assertTrue(d.cancelled)
        self.assertEqual(d.severity, 0)
        self.assertEqual(flood_severity("51", "氾濫発生情報"), 5)
        self.assertEqual(flood_severity("40", "氾濫危険情報"), 4)
        self.assertEqual(flood_severity("21", "氾濫注意情報"), 2)
        self.assertEqual(flood_severity("10", "氾濫注意情報解除"), 0)


class SedimentTest(unittest.TestCase):
    def test_警戒中の市町村だけを完全集合として取り出す(self):
        s = parse_sediment_telegram(fixture("jma-xml-vxww50-sediment.xml"))
        self.assertIsNotNone(s)
        assert s is not None
        self.assertEqual(s.pref_name, "新潟県")
        self.assertEqual(
            sorted(d.city_name for d in s.drafts), ["上越市", "刈羽村", "柏崎市"]
        )
        self.assertEqual(s.drafts[0].key, "sediment:新潟県:柏崎市")
        self.assertFalse(s.drafts[0].released)
        self.assertEqual(s.drafts[0].time, "2026-11-21T19:42:00+09:00")
        codes = {d.city_name: d.city_code for d in s.drafts}
        self.assertEqual(codes["柏崎市"], "1520500")
        self.assertEqual(codes["上越市"], "1522200")
        self.assertEqual(codes["刈羽村"], "1550400")

    def test_全解除電文は下書き0件でスコープを返す(self):
        s = parse_sediment_telegram(fixture("jma-xml-vxww50-sediment-release.xml"))
        self.assertIsNotNone(s)
        assert s is not None
        self.assertEqual(s.pref_name, "新潟県")
        self.assertEqual(s.drafts, [])


class TornadoTest(unittest.TestCase):
    def test_両コードが同じキーへ統合され目撃が区別される(self):
        d50 = parse_tornado_telegram(fixture("jma-xml-vphw50-tornado.xml"), "VPHW50")
        d51 = parse_tornado_telegram(fixture("jma-xml-vphw51-tornado.xml"), "VPHW51")
        self.assertIsNotNone(d50)
        self.assertIsNotNone(d51)
        assert d50 is not None and d51 is not None
        self.assertEqual(d50.key, "tornado:気象庁本庁:2026-11-24T18:03:00+09:00:東京都気象防災速報（竜巻注意）:伊豆諸島南部")
        self.assertEqual(d51.key, d50.key)
        self.assertFalse(d50.witnessed)
        self.assertTrue(d51.witnessed)
        self.assertEqual(d50.areas, ["伊豆諸島南部"])
        self.assertEqual(d50.valid_until, "2026-11-24T19:10:00+09:00")


class RecordRainTest(unittest.TestCase):
    def test_見出しから地点と雨量と解析種別を取り出す(self):
        d = parse_record_rain_telegram(fixture("jma-xml-vpoa50-record-rain.xml"))
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.key, "record-rain:金沢地方気象台:2018-10-19T10:00:00+09:00:石川県記録的短時間大雨情報:能登")
        self.assertEqual(d.areas, ["能登"])
        self.assertEqual(d.station, "珠洲市付近")
        self.assertEqual(d.rainfall_mm, 100)
        self.assertEqual(d.rainfall_label, "約１００ミリ")
        self.assertEqual(d.rainfall_type, "analysis")


class LinearRainTest(unittest.TestCase):
    def test_顕著な大雨だけが変換され通常の気象情報は変換されない(self):
        d = parse_linear_rain_telegram(fixture("jma-xml-vpfj50-linear-rain.xml"))
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.key, "linear-rain:福岡管区気象台:2026-07-10T11:35:00+09:00:顕著な大雨に関する福岡県気象情報")
        self.assertEqual(d.title, "顕著な大雨に関する福岡県気象情報")
        self.assertIn("線状降水帯", d.text)
        self.assertIsNone(parse_linear_rain_telegram(fixture("jma-xml-vpfj50-weather.xml")))


class WeatherInfoTest(unittest.TestCase):
    def test_話題性のある電文が標題由来の分類で変換される(self):
        rain = parse_weather_info_telegram(fixture("jma-xml-vpfj50-weather-heavy-rain.xml"))
        self.assertIsNotNone(rain)
        assert rain is not None
        self.assertEqual(rain.kind, "weather-info")
        self.assertEqual(rain.key, "weather-info:福岡管区気象台:2026-07-10T11:35:00+09:00:大雨に関する福岡県気象情報")
        self.assertEqual(rain.category, "大雨")
        self.assertEqual(rain.title, "大雨に関する福岡県気象情報")
        self.assertIn("土砂災害", rain.text)
        snow = parse_weather_info_telegram(fixture("jma-xml-vpfj50-weather-heavy-snow.xml"))
        self.assertIsNotNone(snow)
        assert snow is not None
        self.assertEqual(snow.category, "大雪・暴風雪")
        typhoon = parse_weather_info_telegram(fixture("jma-xml-vpfj50-weather-typhoon.xml"))
        self.assertIsNotNone(typhoon)
        assert typhoon is not None
        self.assertEqual(typhoon.category, "台風")

    def test_分類のキーワード表を覆う(self):
        self.assertEqual(weather_info_category("大雪に関する気象情報"), "大雪・暴風雪")
        self.assertEqual(weather_info_category("暴風雪に関する気象情報"), "大雪・暴風雪")
        self.assertEqual(weather_info_category("台風第３号に関する気象情報"), "台風")
        self.assertEqual(weather_info_category("大雨に関する気象情報"), "大雨")
        self.assertEqual(weather_info_category("高温に関する気象情報"), "高温")
        self.assertEqual(weather_info_category("低温に関する気象情報"), "低温")
        self.assertEqual(weather_info_category("少雨に関する気象情報"), "少雨")
        self.assertEqual(weather_info_category("早期天候情報"), "早期天候")
        self.assertEqual(weather_info_category("黄砂に関する気象情報"), "その他")

    def test_定常解説は意図的に対象外(self):
        self.assertIsNone(parse_weather_info_telegram(fixture("jma-xml-vpfj50-weather.xml")))


class QuakeAdvisoryTest(unittest.TestCase):
    def test_vyse50はnankai_temporaryでキーワードを標題から取る(self):
        d = parse_quake_advisory_telegram(fixture("jma-xml-vyse50-quake-advisory.xml"), "VYSE50")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.kind, "quake-advisory")
        self.assertEqual(d.key, "quake-advisory:気象庁:2026-11-26T16:30:00+09:00:VYSE50")
        self.assertEqual(d.category, "nankai-temporary")
        self.assertEqual(d.keyword, "巨大地震注意")
        self.assertEqual(d.office, "気象庁")
        self.assertEqual(d.title, "南海トラフ地震臨時情報（巨大地震注意）")
        self.assertIn("防災対応", d.headline)
        self.assertIn("モーメントマグニチュード", d.text)
        self.assertEqual(d.report_datetime, "2026-11-26T16:30:00+09:00")
        self.assertEqual(d.time, d.report_datetime)

    def test_系統はコードで決まりキーワードはvyse50だけ(self):
        self.assertEqual(quake_advisory_category_of("VYSE50"), "nankai-temporary")
        self.assertEqual(quake_advisory_category_of("VYSE51"), "nankai-commentary")
        self.assertEqual(quake_advisory_category_of("VYSE52"), "nankai-commentary")
        self.assertEqual(quake_advisory_category_of("VYSE60"), "hokkaido-sanriku")
        self.assertIsNone(quake_advisory_category_of("VYSE53"))
        commentary = parse_quake_advisory_telegram(
            fixture("jma-xml-vyse50-quake-advisory.xml"), "VYSE51"
        )
        self.assertIsNotNone(commentary)
        assert commentary is not None
        self.assertEqual(commentary.category, "nankai-commentary")
        self.assertIsNone(commentary.keyword)
        sanriku = parse_quake_advisory_telegram(
            fixture("jma-xml-vyse50-quake-advisory.xml"), "VYSE60"
        )
        self.assertIsNotNone(sanriku)
        assert sanriku is not None
        self.assertEqual(sanriku.category, "hokkaido-sanriku")
        investigating = parse_quake_advisory_telegram(
            fixture("jma-xml-vyse50-quake-advisory.xml").replace(
                "南海トラフ地震臨時情報（巨大地震注意）", "南海トラフ地震臨時情報（調査中）"
            ),
            "VYSE50",
        )
        self.assertIsNotNone(investigating)
        assert investigating is not None
        self.assertEqual(investigating.keyword, "調査中")
        self.assertIsNone(
            parse_quake_advisory_telegram(fixture("jma-xml-vyse50-quake-advisory.xml"), "VYSE53")
        )


class VolcanoTest(unittest.TestCase):
    def test_降灰予報の実電文から名称とレベルと対象市町村を取る(self):
        d = parse_volcano_telegram(fixture("jma-xml-vfvo53-volcano.xml"), "VFVO53")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.key, "volcano:霧島山（新燃岳）:降灰予報:2026-11-26T11:00:00+09:00")
        self.assertEqual(d.category, "降灰予報")
        self.assertEqual(d.level, 2)
        self.assertEqual(d.level_name, "火口周辺規制")
        self.assertIn("宮崎県都城市", d.areas)
        self.assertGreaterEqual(len(d.areas), 20)

    def test_解説情報はレベル3で観測報にレベルは無い(self):
        d51 = parse_volcano_telegram(fixture("jma-xml-vfvo51-volcano.xml"), "VFVO51")
        self.assertIsNotNone(d51)
        assert d51 is not None
        self.assertEqual(d51.volcano_name, "桜島")
        self.assertEqual(d51.category, "解説情報")
        self.assertEqual(d51.level, 3)
        self.assertEqual(d51.level_name, "入山規制")
        d52 = parse_volcano_telegram(fixture("jma-xml-vfvo52-volcano.xml"), "VFVO52")
        self.assertIsNotNone(d52)
        assert d52 is not None
        self.assertEqual(d52.category, "観測報")
        self.assertIsNone(d52.level)
        self.assertIn("噴火", d52.headline)

    def test_火山コードと座標が電文から運ばれる(self):
        d51 = parse_volcano_telegram(fixture("jma-xml-vfvo51-volcano.xml"), "VFVO51")
        self.assertIsNotNone(d51)
        assert d51 is not None
        self.assertEqual(d51.volcano_code, "506")
        self.assertEqual(d51.lat, 31.5925)
        self.assertEqual(d51.lon, 130.6567)
        d53 = parse_volcano_telegram(fixture("jma-xml-vfvo53-volcano.xml"), "VFVO53")
        self.assertIsNotNone(d53)
        assert d53 is not None
        self.assertEqual(d53.volcano_code, "551")
        self.assertEqual(d53.lat, 31.9095)
        self.assertEqual(d53.lon, 130.8863)

    def test_火口座標が代表座標より優先される(self):
        d52 = parse_volcano_telegram(fixture("jma-xml-vfvo52-volcano.xml"), "VFVO52")
        self.assertIsNotNone(d52)
        assert d52 is not None
        self.assertEqual(d52.volcano_code, "506")
        self.assertEqual(d52.lat, 31.5772)
        self.assertEqual(d52.lon, 130.6588)

    def test_推定噴煙流向報は分類され構造化要素が本文になる(self):
        d = parse_volcano_telegram(fixture("jma-xml-vfvo60-volcano.xml"), "VFVO60")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.category, "推定噴煙流向報")
        self.assertEqual(d.key, "volcano:桜島:推定噴煙流向報:2026-11-30T14:39:00+09:00")
        self.assertEqual(d.volcano_name, "桜島")
        self.assertEqual(d.volcano_code, "506")
        self.assertEqual(d.lat, 31.5772)
        self.assertEqual(d.lon, 130.6588)
        self.assertIsNone(d.level)
        self.assertEqual(d.areas, [])
        self.assertEqual(d.headline, "")
        self.assertIn("噴火日時：2026年11月30日14時26分", d.text)
        self.assertIn("火口：南岳山頂火口", d.text)
        self.assertIn("噴煙の流向：東", d.text)
        self.assertIn("噴煙高度：火口上1100m", d.text)

    def test_推定噴煙流向報は型付きの噴煙と噴火詳細を持つ(self):
        d = parse_volcano_telegram(fixture("jma-xml-vfvo60-volcano.xml"), "VFVO60")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(
            d.plume.to_dict() if d.plume else None,
            {"direction": "東", "heightAboveCraterM": 1100},
        )
        self.assertEqual(
            d.eruption.to_dict() if d.eruption else None,
            {"time": "2026-11-30T14:26:00+09:00", "craterName": "南岳山頂火口"},
        )
        self.assertIsNone(d.ashfall)

    def test_観測報は噴火時刻と火口名を持つ(self):
        d = parse_volcano_telegram(fixture("jma-xml-vfvo52-volcano.xml"), "VFVO52")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(
            d.eruption.to_dict() if d.eruption else None,
            {"time": "2026-11-23T09:54:00+09:00", "craterName": "南岳山頂火口"},
        )
        self.assertIsNone(d.plume)
        self.assertIsNone(d.ashfall)

    def test_降灰予報は時間帯ごとの範囲ポリゴンと噴石到達を持つ(self):
        d = parse_volcano_telegram(fixture("jma-xml-vfvo53-volcano.xml"), "VFVO53")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertIsNone(d.plume)
        self.assertIsNotNone(d.ashfall)
        assert d.ashfall is not None
        self.assertEqual(len(d.ashfall.windows), 6)
        w0 = d.ashfall.windows[0]
        self.assertEqual(w0.start_time, "2026-11-26T12:00:00+09:00")
        self.assertEqual(w0.end_time, "2026-11-26T15:00:00+09:00")
        self.assertEqual(w0.direction, "北東")
        self.assertEqual(w0.distance_km, 70)
        self.assertEqual(len(w0.polygon), 112)
        self.assertEqual(w0.polygon[0], {"lat": 32.3201, "lon": 131.44})
        self.assertIn("宮崎県都城市", w0.areas)
        self.assertEqual(d.ashfall.ejecta_distance_km, 4)
        self.assertEqual(d.ashfall.ejecta_size_cm, 1)

    def test_降灰ポリゴンは10進数度ペアを解釈し不正な表記を落とす(self):
        self.assertEqual(
            parse_ashfall_polygon("+32.3201+131.4400/+32.3233+131.4600/+32.3200+131.4800/"),
            [
                {"lat": 32.3201, "lon": 131.44},
                {"lat": 32.3233, "lon": 131.46},
                {"lat": 32.32, "lon": 131.48},
            ],
        )
        self.assertEqual(parse_ashfall_polygon("+32.3201+131.4400/garbage/+32.3200+131.4800/"), [])
        self.assertEqual(parse_ashfall_polygon(""), [])
        self.assertEqual(
            parse_ashfall_polygon("+95.0000+131.4400/+32.3201+131.4400/+32.3200+131.4800/"), []
        )

    def test_分類はコードでも行える(self):
        self.assertEqual(volcano_category("推定噴煙流向報", "VFVO60"), "推定噴煙流向報")
        self.assertEqual(volcano_category("", "VFVO60"), "推定噴煙流向報")
        self.assertEqual(volcano_category("", "VFVO99"), "その他")

    def test_iso6709座標は厳密に解釈し不正値を落とす(self):
        self.assertEqual(
            parse_iso6709_coordinate("+3135.55+13039.40+1117/"),
            {"lat": 31.5925, "lon": 130.6567},
        )
        self.assertEqual(
            parse_iso6709_coordinate("-3345.00-07030.00/"), {"lat": -33.75, "lon": -70.5}
        )
        self.assertIsNone(parse_iso6709_coordinate(""))
        self.assertIsNone(parse_iso6709_coordinate("北緯31度"))
        self.assertIsNone(parse_iso6709_coordinate("+3160.00+13039.40/"))
        self.assertIsNone(parse_iso6709_coordinate("+9135.55+13039.40/"))
        self.assertIsNone(parse_iso6709_coordinate("+3135.55/"))


class WarningTest(unittest.TestCase):
    def test_官署コードをファイル名から取り出す(self):
        self.assertEqual(
            extract_office_code(
                "https://www.data.jma.go.jp/developer/xml/data/20261130030321_0_VPWW53_080000.xml"
            ),
            "080000",
        )
        self.assertEqual(extract_office_code("https://example.jp/no-office.xml"), "")

    def test_発表形は有効な区域だけが下書きになる(self):
        w = parse_warning_telegram(fixture("jma-xml-vpww53-warning-ibaraki.xml"), "080000")
        self.assertIsNotNone(w)
        assert w is not None
        self.assertEqual(w.office_code, "080000")
        self.assertEqual(w.report_datetime, "2026-11-30T12:03:00+09:00")
        self.assertEqual(len(w.drafts), 1)
        d = w.drafts[0]
        self.assertEqual(d.kind, "warning")
        self.assertEqual(d.key, "warning:080000:080020")
        self.assertEqual(d.office_code, "080000")
        self.assertEqual(d.pref_name, "茨城県")
        self.assertEqual(d.area_code, "080020")
        self.assertEqual(d.area_name, "南部")
        self.assertEqual(d.report_datetime, "2026-11-30T12:03:00+09:00")
        self.assertEqual(d.time, d.report_datetime)
        self.assertEqual(d.headline, "南部では、強風や高波に注意してください。")
        self.assertFalse(d.released)
        self.assertEqual(
            [[x.code, x.name, x.status, x.severity] for x in d.warnings],
            [["15", "強風注意報", "発表", 2], ["16", "波浪注意報", "発表", 2]],
        )
        self.assertEqual(d.max_severity, 2)

    def test_継続形は複数区域と複数種別の現況を持つ(self):
        w = parse_warning_telegram(fixture("jma-xml-vpww53-warning-akita.xml"), "050000")
        self.assertIsNotNone(w)
        assert w is not None
        self.assertEqual(len(w.drafts), 2)
        coast = next(d for d in w.drafts if d.area_code == "050010")
        self.assertEqual(coast.area_name, "沿岸")
        self.assertEqual(coast.pref_name, "秋田県")
        self.assertEqual(
            [x.name for x in coast.warnings],
            ["大雨注意報", "強風注意報", "波浪注意報", "雷注意報"],
        )
        self.assertTrue(all(x.status == "継続" for x in coast.warnings))
        inland = next(d for d in w.drafts if d.area_code == "050020")
        self.assertEqual([x.name for x in inland.warnings], ["雷注意報"])

    def test_一部解除では解除種別が落ち空いた区域が消える(self):
        w = parse_warning_telegram(fixture("jma-xml-vpww53-warning-release.xml"), "013000")
        self.assertIsNotNone(w)
        assert w is not None
        self.assertEqual(w.report_datetime, "2026-11-30T03:31:00+09:00")
        self.assertEqual(len(w.drafts), 1)
        d = w.drafts[0]
        self.assertEqual(d.area_code, "013010")
        self.assertEqual(d.area_name, "網走地方")
        self.assertEqual([[x.name, x.status] for x in d.warnings], [["波浪注意報", "継続"]])

    def test_警報級は重要度3を持つ(self):
        w = parse_warning_telegram(fixture("jma-xml-vpww53-warning-ishikawa.xml"), "170000")
        self.assertIsNotNone(w)
        assert w is not None
        self.assertEqual(len(w.drafts), 2)
        noto = next(d for d in w.drafts if d.area_code == "170020")
        self.assertEqual(noto.max_severity, 3)
        self.assertEqual(
            [[x.code, x.name, x.severity] for x in noto.warnings],
            [
                ["07", "波浪警報", 3],
                ["10", "大雨注意報", 2],
                ["15", "強風注意報", 2],
                ["14", "雷注意報", 2],
            ],
        )
        kaga = next(d for d in w.drafts if d.area_code == "170010")
        self.assertEqual(kaga.max_severity, 2)

    def test_全解除は下書きなしで官署と発表日時を返す(self):
        w = parse_warning_telegram(fixture("jma-xml-vpww53-warning-allclear.xml"), "013000")
        self.assertIsNotNone(w)
        assert w is not None
        self.assertEqual(w.office_code, "013000")
        self.assertEqual(w.report_datetime, "2026-11-30T03:31:00+09:00")
        self.assertEqual(w.drafts, [])

    def test_警報でない電文と壊れた入力はnone(self):
        self.assertIsNone(parse_warning_telegram(fixture("jma-xml-vxww50-sediment.xml"), "150000"))
        self.assertIsNone(parse_warning_telegram("not xml", "130000"))
        self.assertIsNone(parse_warning_telegram("", "130000"))


# ------------------------------------------
# 🚢 海上警報 (Node 版の鏡像)
# ------------------------------------------
class MarineWarningTest(unittest.TestCase):
    def test_vpzu54は全般海上警報として構造化され見出しが生成される(self):
        d = parse_marine_warning_telegram(fixture("jma-xml-vpzu54-marine-warning.xml"), "VPZU54")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.kind, "marine-warning")
        self.assertEqual(d.category, "general")
        # 🏢 編集官署 (気象庁本庁) がキーと office の正
        self.assertEqual(d.key, "marine-warning:VPZU54:気象庁本庁:2026-12-03T05:25:00+09:00:全般海上警報:低気圧、日本海、黄海、東シナ海、緯度経度領域、オホーツク海、カムチャツカの東")
        self.assertEqual(d.office, "気象庁本庁")
        self.assertEqual(d.title, "全般海上警報")
        self.assertEqual(len(d.warnings), 6)
        self.assertEqual(
            [(w.name, w.code) for w in d.warnings],
            [
                ("海上強風警報", "21"),
                ("海上強風警報", "21"),
                ("海上濃霧警報", "11"),
                ("海上濃霧警報", "11"),
                ("海上着氷警報", "10"),
                ("海上着氷警報", "10"),
            ],
        )
        # 📌 海上着氷警報は VPZU54 (R08) にだけある項目。旧書式
        # VPZU52 を正にすると欠落する (VPZU54 採用の根拠)
        self.assertIn("海上着氷警報", [w.name for w in d.warnings])
        # 📢 見出しは種別ごとに海域をまとめて決定的に生成する
        self.assertEqual(
            d.headline,
            "海上強風警報（低気圧）、海上濃霧警報（日本海、黄海、東シナ海、緯度経度領域）、海上着氷警報（オホーツク海、日本海、カムチャツカの東）",
        )
        self.assertEqual(d.valid_until, "2026-12-04T03:00:00+09:00")
        self.assertEqual(d.time, "2026-12-03T05:25:00+09:00")

    def test_vpcu51は地方海上警報として編集官署で発行される(self):
        d = parse_marine_warning_telegram(fixture("jma-xml-vpcu51-marine-warning-nagasaki.xml"), "VPCU51")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.category, "local")
        # 🏢 PublishingOffice は福岡管区気象台だが、実発表官署である
        # 編集官署 (長崎地方気象台) を正とする
        self.assertEqual(d.office, "長崎地方気象台")
        self.assertEqual(d.key, "marine-warning:VPCU51:長崎地方気象台:2026-12-03T05:35:00+09:00:長崎海上気象:長崎西海上、済州島西海上")
        self.assertEqual(
            [(w.name, w.areas) for w in d.warnings],
            [
                ("海上風警報", ["長崎西海上"]),
                ("海上濃霧警報", ["済州島西海上"]),
                ("海上濃霧警報", ["長崎西海上"]),
            ],
        )
        self.assertEqual(d.areas, ["長崎西海上", "済州島西海上"])
        self.assertEqual(d.headline, "海上風警報（長崎西海上）、海上濃霧警報（済州島西海上、長崎西海上）")

    def test_vpcu51沖縄は濃霧警報1件(self):
        d = parse_marine_warning_telegram(fixture("jma-xml-vpcu51-marine-warning-okinawa.xml"), "VPCU51")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.office, "沖縄気象台")
        self.assertEqual(
            [w.to_dict() for w in d.warnings],
            [{"name": "海上濃霧警報", "code": "11", "areas": ["東シナ海南部"]}],
        )
        self.assertEqual(d.headline, "海上濃霧警報（東シナ海南部）")

    def test_系統対応と見出しヘルパと対象外コード(self):
        self.assertEqual(marine_warning_category_of("VPZU54"), "general")
        self.assertEqual(marine_warning_category_of("VPZU53"), "general")
        self.assertEqual(marine_warning_category_of("VPCU51"), "local")
        self.assertIsNone(marine_warning_category_of("VPZU52"))
        self.assertIsNone(marine_warning_category_of("VPWW53"))
        # 📢 生成見出し: 同種別は海域を統合し、種別が無ければ
        # フォールバックをそのまま返す
        self.assertEqual(
            marine_warning_headline(
                [
                    MarineWarningEntry(name="海上風警報", code="20", areas=["A"]),
                    MarineWarningEntry(name="海上風警報", code="20", areas=["B", "A"]),
                ],
                "fb",
            ),
            "海上風警報（A、B）",
        )
        self.assertEqual(marine_warning_headline([], "fb"), "fb")
        # 📌 対象外コード・解釈できない入力は None
        self.assertIsNone(parse_marine_warning_telegram(fixture("jma-xml-vpzu54-marine-warning.xml"), "VPZU52"))
        self.assertIsNone(parse_marine_warning_telegram("not xml", "VPZU54"))
        self.assertIsNone(parse_marine_warning_telegram("", "VPCU51"))


class MarineForecastTest(unittest.TestCase):
    def test_vpcy51は予報時点で有効な警報と対象海域を持つ(self):
        d = parse_marine_forecast_telegram(fixture("jma-xml-vpcy51-marine-forecast.xml"), "VPCY51")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.kind, "marine-forecast")
        self.assertEqual(d.key, "marine-forecast:VPCY51:長崎地方気象台:2026-12-03T07:00:00+09:00:長崎海上気象:済州島西海上、長崎西海上、女島南西海上、九州西方海上")
        self.assertEqual(d.office, "長崎地方気象台")
        self.assertEqual(d.areas, ["済州島西海上", "長崎西海上", "女島南西海上", "九州西方海上"])
        # ⚠️ Body/Warning の有効な警報だけが入る (「海上警報なし」の
        # 海域 女島南西海上 は Kind を持たないため warnings には無い)
        self.assertEqual(
            [w.to_dict() for w in d.warnings],
            [
                {"name": "海上濃霧警報", "code": "11", "areas": ["済州島西海上"]},
                {"name": "海上風警報", "code": "20", "areas": ["長崎西海上"]},
                {"name": "海上濃霧警報", "code": "11", "areas": ["長崎西海上"]},
            ],
        )
        self.assertEqual(d.target_date_time, "2026-12-03T07:00:00+09:00")
        self.assertEqual(d.headline, "長崎海上気象")  # Headline/Text が空のため標題
        self.assertIsNone(parse_marine_forecast_telegram("not xml", "VPCY51"))


class ForecastTest(unittest.TestCase):
    def test_vpfd51は府県天気予報として区域を持つ(self):
        d = parse_forecast_telegram(fixture("jma-xml-vpfd51-forecast.xml"), "VPFD51")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.kind, "forecast")
        self.assertEqual(d.category, "daily")
        self.assertEqual(d.key, "forecast:VPFD51:室蘭地方気象台:2026-12-03T11:00:00+09:00:胆振・日高地方府県天気予報:胆振地方、日高地方")
        self.assertEqual(d.areas, ["胆振地方", "日高地方"])
        self.assertEqual(d.target_date_time, "2026-12-03T11:00:00+09:00")
        self.assertEqual(d.headline, "胆振・日高地方府県天気予報")

    def test_vpfg50は概況で区域を持たない(self):
        d = parse_forecast_telegram(fixture("jma-xml-vpfg50-forecast-overview.xml"), "VPFG50")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.category, "overview")
        self.assertEqual(d.areas, [])
        self.assertTrue(d.text.startswith("北海道付近は、３日は日本海から前線を伴った低気圧が近づき"))
        self.assertEqual(d.headline, "天気概況")

    def test_vpfw50は週間で系統対応と対象外コード(self):
        d = parse_forecast_telegram(fixture("jma-xml-vpfw50-forecast-weekly.xml"), "VPFW50")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.category, "weekly")
        self.assertEqual(d.key, "forecast:VPFW50:名古屋地方気象台:2026-12-03T11:00:00+09:00:愛知県府県週間天気予報:愛知県")
        self.assertEqual(d.areas, ["愛知県"])
        self.assertEqual(d.target_date_time, "2026-12-04T00:00:00+09:00")
        self.assertEqual(forecast_category_of("VPFD51"), "daily")
        self.assertEqual(forecast_category_of("VPFG50"), "overview")
        self.assertEqual(forecast_category_of("VPFW50"), "weekly")
        self.assertIsNone(forecast_category_of("VPFD60"))
        self.assertIsNone(parse_forecast_telegram(fixture("jma-xml-vpfd51-forecast.xml"), "VPFD60"))
        self.assertIsNone(parse_forecast_telegram("not xml", "VPFD51"))


class OutlookTest(unittest.TestCase):
    def test_vpfd60とvpfd61は早期注意情報でキーがコードで分かれる(self):
        d60 = parse_outlook_telegram(fixture("jma-xml-vpfd60-outlook-possibility.xml"), "VPFD60")
        d61 = parse_outlook_telegram(fixture("jma-xml-vpfd61-outlook-possibility.xml"), "VPFD61")
        self.assertIsNotNone(d60)
        self.assertIsNotNone(d61)
        assert d60 is not None and d61 is not None
        self.assertEqual(d60.category, "possibility")
        self.assertEqual(d61.category, "possibility")
        # 📌 同官署・同時刻の並行発表でもキーが衝突しない (キーに
        # 電文コードを含む理由)
        self.assertEqual(d60.key, "outlook:VPFD60:室蘭地方気象台:2026-12-03T11:00:00+09:00:胆振・日高地方警報級の可能性（明日まで）:胆振地方、日高地方")
        self.assertEqual(d61.key, "outlook:VPFD61:室蘭地方気象台:2026-12-03T11:00:00+09:00:胆振・日高地方早期注意情報（明後日まで）:胆振地方、日高地方")
        self.assertNotEqual(d60.key, d61.key)
        self.assertEqual(d60.areas, ["胆振地方", "日高地方"])
        self.assertIn("胆振地方では、４日までの期間内に", d60.text)
        self.assertIn("胆振地方では、５日までの期間内に", d61.text)

    def test_vpfw60は確率表のみでも変換される(self):
        d = parse_outlook_telegram(fixture("jma-xml-vpfw60-outlook-possibility.xml"), "VPFW60")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.category, "possibility")
        self.assertEqual(d.areas, ["鳥取県"])
        self.assertEqual(d.text, "")  # 確率表のみで散文 Text を持たない
        self.assertEqual(d.headline, "鳥取県早期注意情報（明々後日以降）")
        self.assertEqual(d.target_date_time, "2026-12-05T00:00:00+09:00")

    def test_vpaw51は早期天候情報で有効期限を持つ(self):
        d = parse_outlook_telegram(fixture("jma-xml-vpaw51-outlook-early-weather.xml"), "VPAW51")
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.category, "early-weather")
        self.assertEqual(d.key, "outlook:VPAW51:鹿児島地方気象台:2026-11-30T14:30:00+09:00:高温に関する早期天候情報（九州南部・奄美地方）:九州南部・奄美地方")
        self.assertEqual(d.areas, ["九州南部・奄美地方"])
        self.assertEqual(d.valid_until, "2026-12-05T14:30:00+09:00")
        self.assertIn("５日平均地域気温平年差", d.text)

    def test_vpzk50とvpck50は季節予報で見出し文をそのまま持つ(self):
        z = parse_outlook_telegram(fixture("jma-xml-vpzk50-outlook-seasonal.xml"), "VPZK50")
        self.assertIsNotNone(z)
        assert z is not None
        self.assertEqual(z.category, "seasonal")
        # 📢 季節予報は Headline/Text を持つ数少ない予報系電文。
        # 原文をそのまま見出しにする
        self.assertEqual(
            z.headline,
            "北日本では期間のはじめに、東・西日本と沖縄・奄美では期間の前半は気温がかなり高くなる見込みです。",
        )
        self.assertIn("全国", z.areas)
        self.assertIn("北日本", z.areas)
        self.assertEqual(z.target_date_time, "2026-11-28T00:00:00+09:00")
        c = parse_outlook_telegram(fixture("jma-xml-vpck50-outlook-seasonal.xml"), "VPCK50")
        self.assertIsNotNone(c)
        assert c is not None
        self.assertEqual(c.category, "seasonal")
        self.assertEqual(c.office, "沖縄気象台")
        self.assertEqual(c.areas, ["沖縄地方"])
        self.assertEqual(c.headline, "期間の前半は、気温がかなり高くなる見込みです。")

    def test_vpzk70とvpck70は2週間気温予報で系統対応(self):
        z = parse_outlook_telegram(fixture("jma-xml-vpzk70-outlook-2week.xml"), "VPZK70")
        self.assertIsNotNone(z)
        assert z is not None
        self.assertEqual(z.category, "two-week")
        self.assertEqual(z.areas, [])  # 概況は散文のみで区域を持たない
        self.assertIn("北海道地方の気温は", z.text)
        c = parse_outlook_telegram(fixture("jma-xml-vpck70-outlook-2week.xml"), "VPCK70")
        self.assertIsNotNone(c)
        assert c is not None
        self.assertEqual(c.category, "two-week")
        self.assertEqual(len(c.areas), 16)
        self.assertIn("関東甲信地方", c.areas)
        self.assertEqual(outlook_category_of("VPFD60"), "possibility")
        self.assertEqual(outlook_category_of("VPFD61"), "possibility")
        self.assertEqual(outlook_category_of("VPFW60"), "possibility")
        self.assertEqual(outlook_category_of("VPAW51"), "early-weather")
        self.assertEqual(outlook_category_of("VPZK50"), "seasonal")
        self.assertEqual(outlook_category_of("VPCK50"), "seasonal")
        self.assertEqual(outlook_category_of("VPZK70"), "two-week")
        self.assertEqual(outlook_category_of("VPCK70"), "two-week")
        self.assertIsNone(outlook_category_of("VPFD51"))
        self.assertIsNone(parse_outlook_telegram(fixture("jma-xml-vpzk50-outlook-seasonal.xml"), "VPFD51"))
        self.assertIsNone(parse_outlook_telegram("not xml", "VPZK50"))


class KeyCollisionCountermeasureTest(unittest.TestCase):
    """キー衝突対策 (判断記録 3.12、Node 版と同一の検証)。

    変種フィクスチャは実フィクスチャの標題・区域だけを差し替えた
    複製 (書式は実物と同一)。
    """

    def test_weather_info_同官署同時刻で標題が違えばキーが分かれる(self):
        base = fixture("jma-xml-vpfj50-weather-heavy-rain.xml")
        a = parse_weather_info_telegram(base)
        b = parse_weather_info_telegram(
            base.replace("大雨に関する福岡県気象情報", "大雨に関する佐賀県気象情報")
        )
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertEqual(a.office, b.office)
        self.assertEqual(a.report_datetime, b.report_datetime)
        self.assertNotEqual(a.key, b.key)
        # 📌 同一電文の再変換では同じキー (再配信・訂正の同一視)
        self.assertEqual(parse_weather_info_telegram(base).key, a.key)

    def test_tornado_head標題が違えばキーが分かれる(self):
        base = fixture("jma-xml-vphw50-tornado.xml")
        a = parse_tornado_telegram(base, "VPHW50")
        b = parse_tornado_telegram(
            base.replace("東京都気象防災速報（竜巻注意）", "神奈川県気象防災速報（竜巻注意）"),
            "VPHW50",
        )
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertEqual(a.report_datetime, b.report_datetime)
        self.assertNotEqual(a.key, b.key)

    def test_record_rain_標題が違えばキーが分かれる(self):
        base = fixture("jma-xml-vpoa50-record-rain.xml")
        a = parse_record_rain_telegram(base)
        b = parse_record_rain_telegram(
            base.replace("石川県記録的短時間大雨情報", "福井県記録的短時間大雨情報")
        )
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertNotEqual(a.key, b.key)

    def test_linear_rain_標題が違えばキーが分かれる(self):
        base = fixture("jma-xml-vpfj50-linear-rain.xml")
        a = parse_linear_rain_telegram(base)
        b = parse_linear_rain_telegram(
            base.replace("顕著な大雨に関する福岡県気象情報", "顕著な大雨に関する佐賀県気象情報")
        )
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertNotEqual(a.key, b.key)

    def test_quake_advisory_vyse51とvyse52はキーが分かれる(self):
        xml = fixture("jma-xml-vyse50-quake-advisory.xml")
        d51 = parse_quake_advisory_telegram(xml, "VYSE51")
        d52 = parse_quake_advisory_telegram(xml, "VYSE52")
        self.assertIsNotNone(d51)
        self.assertIsNotNone(d52)
        # 📌 category は両方とも nankai-commentary で区別できない
        self.assertEqual(d51.category, "nankai-commentary")
        self.assertEqual(d52.category, "nankai-commentary")
        self.assertEqual(d51.report_datetime, d52.report_datetime)
        self.assertNotEqual(d51.key, d52.key)

    def test_marine_warning_海域が違えばキーが分かれる(self):
        base = fixture("jma-xml-vpcu51-marine-warning-nagasaki.xml")
        a = parse_marine_warning_telegram(base, "VPCU51")
        b = parse_marine_warning_telegram(base.replace("長崎西海上", "対馬海上"), "VPCU51")
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertEqual(a.office, b.office)
        self.assertEqual(a.report_datetime, b.report_datetime)
        self.assertNotEqual(a.key, b.key)
        self.assertEqual(parse_marine_warning_telegram(base, "VPCU51").key, a.key)

    def test_forecast_標題が違えばキーが分かれる(self):
        base = fixture("jma-xml-vpfd51-forecast.xml")
        a = parse_forecast_telegram(base, "VPFD51")
        b = parse_forecast_telegram(
            base.replace("胆振・日高地方府県天気予報", "石狩・空知・後志地方府県天気予報"),
            "VPFD51",
        )
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertNotEqual(a.key, b.key)

    def test_key_segment_asciiコロンは全角へ寄せる(self):
        self.assertEqual(key_segment("速報:12時"), "速報：12時")
        self.assertEqual(key_segment("大雨に関する気象情報"), "大雨に関する気象情報")
        self.assertEqual(key_discriminator("", []), "")


# 🌍 遠地地震に関する情報 (VXSE53) のフィクスチャは 2026-11-30 の
# アリューシャン列島 M7.5 の実電文 (初報・更新報の2件、気象庁の
# 長期フィード eqvol_l から取得)。国内の対照フィクスチャ
# (jma-xml-vxse53-quake.xml) は aegis-lib-dmdss の実電文
# フィクスチャ (2026-11-19 の国内地震) の複製
class DistantQuakeTest(unittest.TestCase):
    def test_初報が国外地震の下書きになる(self):
        d = parse_distant_quake_telegram(fixture("jma-xml-vxse53-distant-quake-1.xml"))
        self.assertIsNotNone(d)
        assert d is not None
        self.assertEqual(d.kind, "quake")
        # 📌 同一視キーは全経路共通の「発生時刻 + 座標1桁」
        self.assertEqual(d.key, "551:2026/11/30 12:08:00|@51.6,177.0")
        # 📌 telegram_id は Head の EventID (発生時刻とは別の値が
        # 入る実例: EventID は 12:14:30 で発生時刻 12:08 とずれる)
        self.assertEqual(d.telegram_id, "20261130121430")
        self.assertEqual(d.origin_time, "2026/11/30 12:08:00")
        # 🕐 国外地震の time は発表時刻 (判断記録 25 の慣例)
        self.assertEqual(d.announced_time, "2026/11/30 12:33:00")
        self.assertEqual(d.time, "2026/11/30 12:33:00")
        # 📍 震央地名は詳細震央地名が正 (Name は「アリューシャン列島」)
        self.assertEqual(d.hypocenter, "アリューシャン列島ラット諸島")
        self.assertEqual(d.magnitude, 7.5)
        # 📍 座標は10進数度。深さは値に含まれないため None
        self.assertEqual(d.lat, 51.6)
        self.assertEqual(d.lon, 177.0)
        self.assertIsNone(d.depth_km)
        self.assertEqual(d.max_scale, -1)
        self.assertTrue(d.foreign)
        self.assertEqual(d.issue_type, "Foreign")
        self.assertEqual(d.issue_correct, "発表")
        # 🌊 初報は「日本への津波の有無については現在調査中」
        self.assertEqual(d.tsunami_kind, "Checking")
        self.assertIn("日本への津波の有無については現在調査中です。", d.tsunami_text or "")
        self.assertIn("ＰＴＷＣでは３０日１２時１５分に津波情報を発表しています。", d.tsunami_text or "")
        self.assertEqual(d.points, [])
        self.assertEqual(d.pref_scales, [])
        self.assertIsNone(d.top_point)

    def test_更新報は同じキーで海面変動の見通しになる(self):
        d1 = parse_distant_quake_telegram(fixture("jma-xml-vxse53-distant-quake-1.xml"))
        d2 = parse_distant_quake_telegram(fixture("jma-xml-vxse53-distant-quake-2.xml"))
        self.assertIsNotNone(d1)
        self.assertIsNotNone(d2)
        assert d1 is not None and d2 is not None
        # 📌 続報は同一イベント (キー・電文 ID が不変) として統合される
        self.assertEqual(d2.key, d1.key)
        self.assertEqual(d2.telegram_id, d1.telegram_id)
        self.assertEqual(d2.origin_time, d1.origin_time)
        self.assertEqual(d2.announced_time, "2026/11/30 12:54:00")
        self.assertEqual(d2.time, "2026/11/30 12:54:00")
        # 🌊 更新報は「若干の海面変動・被害の心配なし」= Forecast
        # (「心配はありません」を含むが海面変動の判定が優先する)
        self.assertEqual(d2.tsunami_kind, "Forecast")
        self.assertIn("若干の海面変動があるかもしれませんが、被害の心配はありません。", d2.tsunami_text or "")

    def test_国内のvxse53は変換しない(self):
        self.assertIsNone(parse_distant_quake_telegram(fixture("jma-xml-vxse53-quake.xml")))

    def test_tsunami_kind_from_commentは定型文で判定する(self):
        self.assertEqual(tsunami_kind_from_comment(""), "Unknown")
        self.assertEqual(
            tsunami_kind_from_comment("この地震により、日本の沿岸では若干の海面変動があるかもしれませんが、被害の心配はありません。"),
            "Forecast",
        )
        self.assertEqual(tsunami_kind_from_comment("この地震による津波の心配はありません。"), "None")
        self.assertEqual(tsunami_kind_from_comment("日本への津波の有無については現在調査中です。"), "Checking")
        self.assertEqual(tsunami_kind_from_comment("津波警報を発表しました。"), "Warning")
        self.assertEqual(tsunami_kind_from_comment("大津波警報を発表しました。"), "Warning")
        self.assertEqual(tsunami_kind_from_comment("津波注意報を発表しました。"), "Advisory")
        self.assertEqual(tsunami_kind_from_comment("震源の近傍で津波発生の可能性があります。"), "Unknown")

    def test_parse_decimal_coordinateは10進数度と深さを読む(self):
        self.assertEqual(
            parse_decimal_coordinate("+51.6+177.0/"),
            {"lat": 51.6, "lon": 177.0, "depth_km": None},
        )
        self.assertEqual(
            parse_decimal_coordinate("-33.5-70.6/"),
            {"lat": -33.5, "lon": -70.6, "depth_km": None},
        )
        self.assertEqual(
            parse_decimal_coordinate("+35.0+140.0-10000/"),
            {"lat": 35.0, "lon": 140.0, "depth_km": 10},
        )
        self.assertIsNone(parse_decimal_coordinate(""))
        self.assertIsNone(parse_decimal_coordinate("+95.0+140.0/"))  # 緯度が範囲外


if __name__ == "__main__":
    unittest.main()
