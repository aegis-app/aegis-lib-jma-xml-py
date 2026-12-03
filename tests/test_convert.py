"""変換器の単体テスト (Node 版 tests/convert.test.ts の鏡像)。

フィクスチャの出典は Node 版と同じ (実電文と、実物が無かった
種別については気象庁の公開フォーマット仕様に基づく代替
フィクスチャ)。ストア統合の検証はハブ側に残る (SPLIT-PLAN §5)。
"""

import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_jma_xml import (
    classify_data_code,
    extract_office_code,
    flood_severity,
    parse_ashfall_polygon,
    parse_feed_entries,
    parse_flood_telegram,
    parse_iso6709_coordinate,
    parse_linear_rain_telegram,
    parse_quake_advisory_telegram,
    parse_record_rain_telegram,
    parse_sediment_telegram,
    parse_tornado_telegram,
    parse_volcano_telegram,
    parse_warning_telegram,
    parse_weather_info_telegram,
    quake_advisory_category_of,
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
            "VXSE53": None,
            "VYSE50": "quake-advisory", "VYSE51": "quake-advisory",
            "VYSE52": "quake-advisory", "VYSE60": "quake-advisory", "VYSE53": None,
            "VPZI50": "linear-rain-candidate", "VPCI50": "linear-rain-candidate",
            "VPFI50": "linear-rain-candidate",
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
        self.assertEqual(d50.key, "tornado:気象庁本庁:2026-11-24T18:03:00+09:00")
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
        self.assertEqual(d.key, "record-rain:金沢地方気象台:2018-10-19T10:00:00+09:00")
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
        self.assertEqual(d.key, "linear-rain:福岡管区気象台:2026-07-10T11:35:00+09:00")
        self.assertEqual(d.title, "顕著な大雨に関する福岡県気象情報")
        self.assertIn("線状降水帯", d.text)
        self.assertIsNone(parse_linear_rain_telegram(fixture("jma-xml-vpfj50-weather.xml")))


class WeatherInfoTest(unittest.TestCase):
    def test_話題性のある電文が標題由来の分類で変換される(self):
        rain = parse_weather_info_telegram(fixture("jma-xml-vpfj50-weather-heavy-rain.xml"))
        self.assertIsNotNone(rain)
        assert rain is not None
        self.assertEqual(rain.kind, "weather-info")
        self.assertEqual(rain.key, "weather-info:福岡管区気象台:2026-07-10T11:35:00+09:00")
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
        self.assertEqual(d.key, "quake-advisory:気象庁:2026-11-26T16:30:00+09:00")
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


if __name__ == "__main__":
    unittest.main()
