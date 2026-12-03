"""警報の共通表の単体テスト (Node 版 tests/tables.test.ts の鏡像)。"""

import unittest

import _bootstrap  # noqa: F401
from aegis_lib_jma_xml import JMA_WARNING_CODES, OFFICE_PREF_NAMES, warning_severity


class OfficeCodesTest(unittest.TestCase):
    def test_全58官署が都道府県名へ逆引きできる(self):
        self.assertEqual(len(OFFICE_PREF_NAMES), 58)
        self.assertEqual(OFFICE_PREF_NAMES["130000"], "東京都")
        self.assertEqual(OFFICE_PREF_NAMES["011000"], "北海道")
        self.assertEqual(OFFICE_PREF_NAMES["460040"], "鹿児島県")
        self.assertEqual(OFFICE_PREF_NAMES["474000"], "沖縄県")


class WarningSeverityTest(unittest.TestCase):
    def test_特別警報4_警報3_注意報2(self):
        self.assertEqual(warning_severity("33", "大雨特別警報"), 4)
        self.assertEqual(warning_severity("03", "大雨警報"), 3)
        self.assertEqual(warning_severity("14", "雷注意報"), 2)
        # 📌 コード表に無いコードは名称の末尾で判定する
        self.assertEqual(warning_severity("99", "その他の警報・注意報（コード99）"), 2)

    def test_コード表がvpww53の古典的な種別を覆う(self):
        self.assertEqual(JMA_WARNING_CODES["10"], "大雨注意報")
        self.assertEqual(JMA_WARNING_CODES["07"], "波浪警報")
        self.assertEqual(JMA_WARNING_CODES["33"], "大雨特別警報")


if __name__ == "__main__":
    unittest.main()
