"""JMA XML ソースの単体テスト (Node 版 tests/source.test.ts の鏡像)。

既読管理・再試行・永続化と、変換できない電文を既読にしない作法
(判断記録 37) を固定する。
"""

import tempfile
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_jma_xml import JmaXmlSource

FIXTURES = Path(__file__).parent / "fixtures"

FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/extra.xml"
SEDIMENT_URL = "https://www.data.jma.go.jp/developer/xml/data/20261122142857_0_VXWW50_150000.xml"
TORNADO50_URL = "https://www.data.jma.go.jp/developer/xml/data/20261124090308_0_VPHW50_130000.xml"
TORNADO51_URL = "https://www.data.jma.go.jp/developer/xml/data/20261124090309_0_VPHW51_130000.xml"
VOLCANO_URL = "https://www.data.jma.go.jp/developer/xml/data/20261126020045_0_VFVO53_010000.xml"
LINEAR_URL = "https://www.data.jma.go.jp/developer/xml/data/20261126015821_0_VPFJ50_473000.xml"
WARNING_URL = "https://www.data.jma.go.jp/developer/xml/data/20261126020235_0_VPWW53_015000.xml"

BODIES = {
    SEDIMENT_URL: "jma-xml-vxww50-sediment.xml",
    TORNADO50_URL: "jma-xml-vphw50-tornado.xml",
    TORNADO51_URL: "jma-xml-vphw51-tornado.xml",
    VOLCANO_URL: "jma-xml-vfvo53-volcano.xml",
    LINEAR_URL: "jma-xml-vpfj50-linear-rain.xml",
    WARNING_URL: "jma-xml-vpww53-warning-muroran.xml",
}


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def stub_fetch_text(fetched: list, fail_urls: set | None = None):
    fail_urls = fail_urls or set()

    def fetch(url: str) -> str:
        if url == FEED_URL:
            return fixture_text("jma-xml-feed.xml")
        name = BODIES.get(url)
        if name is None:
            raise ValueError(f"unexpected fetch: {url}")
        fetched.append(url)
        if url in fail_urls:
            raise RuntimeError("body fetch failed")
        return fixture_text(name)

    return fetch


class PollFeedTest(unittest.TestCase):
    def test_未読entryが変換され対象外コードは本文を取得しない(self):
        fetched: list = []
        source = JmaXmlSource(fetch_text=stub_fetch_text(fetched))
        result = source.poll_feed(FEED_URL)
        self.assertEqual(result.fetched_entries, 6)
        self.assertEqual(len(fetched), 6)
        self.assertEqual(len(result.failures), 0)
        # 🏔️ 土砂は完全集合型として分かれて返る
        self.assertEqual(result.sediment_prefs, ["新潟県"])
        self.assertGreater(len(result.sediment_drafts), 0)
        # ⚠️ 警報も完全集合型として分かれて返る (室蘭: 胆振・日高の2区域)
        self.assertEqual(result.warning_office_codes, ["015000"])
        self.assertEqual(len(result.warning_drafts), 2)
        self.assertTrue(
            all(d.kind == "warning" and d.office_code == "015000" for d in result.warning_drafts)
        )
        self.assertEqual(result.warning_newest_report_datetime, "2026-11-26T11:02:00+09:00")
        kinds = [d.kind for d in result.drafts]
        self.assertEqual(kinds.count("tornado"), 2)
        self.assertIn("volcano", kinds)
        self.assertIn("linear-rain", kinds)
        self.assertEqual(source.seen_count, 6)

    def test_気象情報は線状降水帯優先で定常解説は下書きにならない(self):
        linear_url = "https://www.data.jma.go.jp/developer/xml/data/20260710023500_0_VPFJ50_400000.xml"
        rain_url = "https://www.data.jma.go.jp/developer/xml/data/20260710023600_0_VPFJ50_400000.xml"
        commentary_url = "https://www.data.jma.go.jp/developer/xml/data/20261126015820_0_VPFJ50_473000.xml"
        bodies = {
            linear_url: fixture_text("jma-xml-vpfj50-linear-rain.xml"),
            rain_url: fixture_text("jma-xml-vpfj50-weather-heavy-rain.xml"),
            commentary_url: fixture_text("jma-xml-vpfj50-weather.xml"),
        }
        entries = "".join(
            f'<entry><title>府県気象情報</title><id>{u}</id><updated>2026-07-10T02:35:00Z</updated><link href="{u}"/></entry>'
            for u in (linear_url, rain_url, commentary_url)
        )
        feed = f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'

        def fetch(url: str) -> str:
            if url == FEED_URL:
                return feed
            body = bodies.get(url)
            if body is None:
                raise ValueError(f"unexpected fetch: {url}")
            return body

        source = JmaXmlSource(fetch_text=fetch)
        result = source.poll_feed(FEED_URL)
        self.assertEqual(sorted(d.kind for d in result.drafts), ["linear-rain", "weather-info"])
        self.assertEqual(source.seen_count, 3)  # 解説も既読にはなる

    def test_既読のentryは2回目のポーリングで再取得しない(self):
        fetched: list = []
        source = JmaXmlSource(fetch_text=stub_fetch_text(fetched))
        source.poll_feed(FEED_URL)
        second = source.poll_feed(FEED_URL)
        self.assertEqual(second.fetched_entries, 0)
        self.assertEqual(len(second.drafts), 0)
        self.assertEqual(len(fetched), 6)

    def test_本文取得に失敗したentryは既読にせず次回再試行する(self):
        fetched: list = []
        fail_urls = {TORNADO50_URL}
        source = JmaXmlSource(fetch_text=stub_fetch_text(fetched, fail_urls))
        first = source.poll_feed(FEED_URL)
        self.assertEqual(len(first.failures), 1)
        self.assertEqual(first.failures[0]["entryId"], TORNADO50_URL)
        self.assertEqual(source.seen_count, 5)
        fail_urls.clear()
        second = source.poll_feed(FEED_URL)
        self.assertEqual(second.fetched_entries, 1)
        self.assertEqual(len(second.failures), 0)
        self.assertEqual(source.seen_count, 6)

    def test_既読はファイルへ永続化され再生成したソースでも効く(self):
        with tempfile.TemporaryDirectory() as dir_:
            seen_file = str(Path(dir_) / "jma-xml-seen.json")
            fetched: list = []
            first = JmaXmlSource(seen_file_path=seen_file, fetch_text=stub_fetch_text(fetched))
            first.poll_feed(FEED_URL)
            self.assertEqual(first.seen_count, 6)
            restored = JmaXmlSource(seen_file_path=seen_file, fetch_text=stub_fetch_text(fetched))
            self.assertEqual(restored.seen_count, 6)
            result = restored.poll_feed(FEED_URL)
            self.assertEqual(result.fetched_entries, 0)

    def test_フィード自体の取得失敗は例外になり既読は変わらない(self):
        def fetch(url: str) -> str:
            raise RuntimeError("feed down")

        source = JmaXmlSource(fetch_text=fetch)
        with self.assertRaises(RuntimeError):
            source.poll_feed(FEED_URL)
        self.assertEqual(source.seen_count, 0)


LONG_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/extra_l.xml"
IBARAKI_NEW_URL = "https://www.data.jma.go.jp/developer/xml/data/20261130030321_0_VPWW53_080000.xml"
IBARAKI_OLD_URL = "https://www.data.jma.go.jp/developer/xml/data/20261130010000_0_VPWW53_080000.xml"
AKITA_URL = "https://www.data.jma.go.jp/developer/xml/data/20261130003725_0_VPWW53_050000.xml"
ISHIKAWA_URL = "https://www.data.jma.go.jp/developer/xml/data/20261124001230_0_VPWW53_170000.xml"


def long_feed_xml(urls: list) -> str:
    entries = "".join(
        f'<entry><title>気象特別警報・警報・注意報</title><id>{u}</id><updated>2026-11-30T03:03:21Z</updated><link href="{u}"/></entry>'
        for u in urls
    )
    return f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'


class WarningSnapshotTest(unittest.TestCase):
    def test_官署ごとに最新のvpww53だけを集め失敗した官署はスコープから外す(self):
        bodies = {
            IBARAKI_NEW_URL: fixture_text("jma-xml-vpww53-warning-ibaraki.xml"),
            IBARAKI_OLD_URL: fixture_text("jma-xml-vpww53-warning-allclear.xml"),
            AKITA_URL: fixture_text("jma-xml-vpww53-warning-akita.xml"),
        }
        fetched: list = []

        def fetch(url: str) -> str:
            if url == LONG_FEED_URL:
                return long_feed_xml([IBARAKI_NEW_URL, AKITA_URL, IBARAKI_OLD_URL, ISHIKAWA_URL])
            fetched.append(url)
            body = bodies.get(url)
            if body is None:
                raise RuntimeError("body down")
            return body

        source = JmaXmlSource(fetch_text=fetch)
        snapshot = source.poll_latest_warning_snapshot(LONG_FEED_URL)
        self.assertEqual(sorted(snapshot.office_codes), ["050000", "080000"])
        self.assertEqual(len(snapshot.failures), 1)
        self.assertEqual(snapshot.failures[0]["officeCode"], "170000")
        self.assertEqual(len([d for d in snapshot.drafts if d.office_code == "080000"]), 1)
        self.assertEqual(len([d for d in snapshot.drafts if d.office_code == "050000"]), 2)
        self.assertNotIn(IBARAKI_OLD_URL, fetched)
        self.assertEqual(snapshot.newest_report_datetime, "2026-11-30T12:03:00+09:00")
        self.assertEqual(source.seen_count, 2)

    def test_フィード自体の取得失敗は例外になる(self):
        def fetch(url: str) -> str:
            raise RuntimeError("feed down")

        source = JmaXmlSource(fetch_text=fetch)
        with self.assertRaises(RuntimeError):
            source.poll_latest_warning_snapshot(LONG_FEED_URL)


class SucceedEmptyGuardTest(unittest.TestCase):
    """🛡️ 構造の番人 (判断記録 37): 変換できない電文は既読にしない。"""

    def test_変換できない電文は既読にせず次回ポーリングで再試行する(self):
        state = {"body": "<html><body>format changed</body></html>", "fetches": 0}
        feed = (
            '<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
            f"<entry><title>大雨警報・洪水警報</title><id>{SEDIMENT_URL}</id>"
            f'<updated>2026-11-22T14:28:57Z</updated><link href="{SEDIMENT_URL}"/></entry></feed>'
        )

        def fetch(url: str) -> str:
            if url == FEED_URL:
                return feed
            if url == SEDIMENT_URL:
                state["fetches"] += 1
                return state["body"]  # type: ignore[return-value]
            raise ValueError(f"unexpected fetch: {url}")

        source = JmaXmlSource(fetch_text=fetch)
        first = source.poll_feed(FEED_URL)
        self.assertEqual(first.fetched_entries, 1)
        self.assertEqual(len(first.failures), 1)
        self.assertEqual(first.sediment_prefs, [])
        self.assertEqual(source.seen_count, 0)
        second = source.poll_feed(FEED_URL)
        self.assertEqual(state["fetches"], 2)
        self.assertEqual(len(second.failures), 1)
        self.assertEqual(source.seen_count, 0)
        state["body"] = fixture_text("jma-xml-vxww50-sediment.xml")
        third = source.poll_feed(FEED_URL)
        self.assertEqual(len(third.failures), 0)
        self.assertEqual(third.sediment_prefs, ["新潟県"])
        self.assertEqual(source.seen_count, 1)

    def test_フィード自体がatomとして解釈できない場合は例外になる(self):
        source = JmaXmlSource(fetch_text=lambda url: "<html><body>maintenance</body></html>")
        with self.assertRaises(ValueError):
            source.poll_feed(FEED_URL)
        self.assertEqual(source.seen_count, 0)

    def test_警報ブートストラップで変換できない電文は既読にせず官署をfailuresに残す(self):
        def fetch(url: str) -> str:
            if url == LONG_FEED_URL:
                return long_feed_xml([AKITA_URL])
            if url == AKITA_URL:
                return "<html><body>format changed</body></html>"
            raise ValueError(f"unexpected fetch: {url}")

        source = JmaXmlSource(fetch_text=fetch)
        snapshot = source.poll_latest_warning_snapshot(LONG_FEED_URL)
        self.assertEqual(snapshot.office_codes, [])
        self.assertEqual(len(snapshot.failures), 1)
        self.assertEqual(snapshot.failures[0]["officeCode"], "050000")
        self.assertEqual(source.seen_count, 0)


# ------------------------------------------
# 🚢🌤️ その他・定時フィードの新種別 (v0.2.0、Node 版の鏡像)
# ------------------------------------------
class NewKindsPollTest(unittest.TestCase):
    def test_その他定時フィードの新種別が変換されvpzu52は取得しない(self):
        other_url = "https://www.data.jma.go.jp/developer/xml/feed/other.xml"
        regular_url = "https://www.data.jma.go.jp/developer/xml/feed/regular.xml"
        zu54 = "https://www.data.jma.go.jp/developer/xml/data/20261202202501_0_VPZU54_010000.xml"
        zu52 = "https://www.data.jma.go.jp/developer/xml/data/20261202202501_0_VPZU52_010000.xml"
        cy51 = "https://www.data.jma.go.jp/developer/xml/data/20261202211006_0_VPCY51_420000.xml"
        fd51 = "https://www.data.jma.go.jp/developer/xml/data/20261203014005_0_VPFD51_013000.xml"
        fd60 = "https://www.data.jma.go.jp/developer/xml/data/20261203014115_0_VPFD60_015000.xml"
        fd61 = "https://www.data.jma.go.jp/developer/xml/data/20261203014115_0_VPFD61_015000.xml"
        bodies = {
            zu54: "jma-xml-vpzu54-marine-warning.xml",
            cy51: "jma-xml-vpcy51-marine-forecast.xml",
            fd51: "jma-xml-vpfd51-forecast.xml",
            fd60: "jma-xml-vpfd60-outlook-possibility.xml",
            fd61: "jma-xml-vpfd61-outlook-possibility.xml",
        }
        fetched: list = []

        def feed_of(urls: list) -> str:
            entries = "".join(
                f'<entry><title>電文</title><id>{u}</id><updated>2026-12-03T02:00:00Z</updated><link href="{u}"/></entry>'
                for u in urls
            )
            return f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'

        def fetch(url: str) -> str:
            if url == other_url:
                return feed_of([zu54, zu52, cy51])
            if url == regular_url:
                return feed_of([fd51, fd60, fd61])
            fetched.append(url)
            name = bodies.get(url)
            if name is None:
                raise ValueError(f"unexpected fetch: {url}")
            return fixture_text(name)

        source = JmaXmlSource(fetch_text=fetch)
        other = source.poll_feed(other_url)
        self.assertEqual([d.kind for d in other.drafts], ["marine-warning", "marine-forecast"])
        self.assertEqual(len(other.failures), 0)
        # 📌 VPZU52 (旧書式の並行配信) は分類で対象外のため本文を
        # 取得しない (fetched_entries は対象コードの2件だけ)
        self.assertEqual(other.fetched_entries, 2)
        self.assertNotIn(zu52, fetched)
        regular = source.poll_feed(regular_url)
        self.assertEqual([d.kind for d in regular.drafts], ["forecast", "outlook", "outlook"])
        # 📌 VPFD60 / VPFD61 は同官署・同時刻でも別イベントになる
        outlook_keys = [d.key for d in regular.drafts if d.kind == "outlook"]
        self.assertEqual(len(set(outlook_keys)), 2)
        self.assertEqual(source.seen_count, 5)


class DistantQuakePollTest(unittest.TestCase):
    def test_vxse53は遠地だけがquakeになり国内は対象外として既読になる(self):
        eqvol_url = "https://www.data.jma.go.jp/developer/xml/feed/eqvol.xml"
        distant_url = "https://www.data.jma.go.jp/developer/xml/data/20261130123300_0_VXSE53_010000.xml"
        domestic_url = "https://www.data.jma.go.jp/developer/xml/data/20261119064400_0_VXSE53_010000.xml"
        bodies = {
            distant_url: "jma-xml-vxse53-distant-quake-1.xml",
            domestic_url: "jma-xml-vxse53-quake.xml",
        }

        def fetch(url: str) -> str:
            if url == eqvol_url:
                return fixture_text("jma-xml-eqvol-feed.xml")
            name = bodies.get(url)
            if name is None:
                raise ValueError(f"unexpected fetch: {url}")
            return fixture_text(name)

        source = JmaXmlSource(fetch_text=fetch)
        result = source.poll_feed(eqvol_url)
        # 📌 VXSE53 は国内・遠地とも分類の対象 (本文を取得する)
        self.assertEqual(result.fetched_entries, 2)
        self.assertEqual(len(result.failures), 0)
        # 🌍 下書きになるのは遠地の1件だけ (国内は P2P / DMDSS 経路の担当)
        self.assertEqual(len(result.drafts), 1)
        d = result.drafts[0]
        self.assertEqual(d.kind, "quake")
        self.assertEqual(d.key, "551:2026/11/30 12:08:00|@51.6,177.0")
        self.assertEqual(d.telegram_id, "20261130121430")
        self.assertTrue(d.foreign)
        # 📌 国内電文は「意図的な対象外」として既読になる (再取得しない)
        self.assertEqual(source.seen_count, 2)


if __name__ == "__main__":
    unittest.main()
