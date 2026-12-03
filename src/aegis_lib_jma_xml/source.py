"""気象庁防災情報XML (PULL型) の取り込み (Python 版)。

Node 版 aegis-lib-jma-xml の source.ts の移植。気象庁が公開する
Atom フィード (随時 / 地震火山) をポーリングし、未読 entry の
本文を取得して変換器 (convert.py) で共通フォーマットの下書きへ
変換する。本モジュールはフィード取得と既読管理 (状態持ち部品)
を担う。

⚠️ 既読管理は必須: 気象庁の運用指針では同一 URL への 1日 10GB 超の
ダウンロードで IP 遮断されるため、entry の <id> で既読を管理し、
取得済み電文の本文は二度と取得しない。本文取得に失敗した entry は
既読にせず、次回ポーリングで再試行する。既読化は変換の後で行う
(判断記録 37): 変換できた電文と、共通部が読める意図的な対象外
電文だけを既読にし、変換できない電文は既読にせず再試行する。

📌 Node 版との表現差: 警報の初期スナップショットは Node 版が
並行取得 (既定8並行) するのに対し、本移植は直列に取得する。
得られる下書き・官署・失敗の集合は同一だが、下書きの並び順は
Node 版 (完了順) と一致しないことがある。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from aegis_lib_core import fetch_text as _core_fetch_text

from .convert import (
    classify_data_code,
    extract_office_code,
    parse_feed_entries,
    parse_flood_telegram,
    parse_forecast_telegram,
    parse_linear_rain_telegram,
    parse_marine_forecast_telegram,
    parse_marine_warning_telegram,
    parse_outlook_telegram,
    parse_distant_quake_telegram,
    parse_quake_advisory_telegram,
    parse_record_rain_telegram,
    parse_sediment_telegram,
    parse_tornado_telegram,
    parse_volcano_telegram,
    parse_warning_telegram,
    parse_weather_info_telegram,
)
from .telegram import parse_telegram_parts
from .types import JmaXmlDraft, SedimentDraft, WarningDraft

# 🌐 フィード URL (高頻度版)
JMA_XML_EXTRA_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/extra.xml"
JMA_XML_EQVOL_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/eqvol.xml"
JMA_XML_EXTRA_L_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/extra_l.xml"
# 🌐 定時フィード (天気予報・長期見通し) とその他フィード
# (海上警報・海上予報)。v0.2.0 で追加した4種別はこの2フィード
# にしか現れない
JMA_XML_REGULAR_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/regular.xml"
JMA_XML_OTHER_FEED_URL = "https://www.data.jma.go.jp/developer/xml/feed/other.xml"

# ------------------------------------------
# 📚 既読管理 (entry ID の永続化)
# ------------------------------------------
SEEN_LIMIT_DEFAULT = 5000


class JmaXmlSeenStore:
    """既読集合 (順序つき。上限で古いものから落とす)。"""

    def __init__(self, file_path: str | None = None, limit: int = SEEN_LIMIT_DEFAULT):
        self._ids: list[str] = []
        self._set: set[str] = set()
        self._file_path = file_path
        self._limit = max(100, limit)

    def load(self) -> None:
        """ファイルから復元する。壊れたファイルは空として扱う。"""
        if not self._file_path:
            return
        try:
            arr = json.loads(Path(self._file_path).read_text(encoding="utf-8"))
            if not isinstance(arr, list):
                return
            for v in arr:
                if isinstance(v, str) and v:
                    self._add_internal(v)
        except Exception:
            # ⚠️ ファイルが無いのは初回起動として正常。壊れている
            # 場合も空から始める
            return

    def has(self, entry_id: str) -> bool:
        return entry_id in self._set

    @property
    def size(self) -> int:
        return len(self._set)

    def mark_seen(self, entry_id: str) -> None:
        self._add_internal(entry_id)

    def _add_internal(self, entry_id: str) -> None:
        if entry_id in self._set:
            return
        self._set.add(entry_id)
        self._ids.append(entry_id)
        while len(self._ids) > self._limit:
            old = self._ids.pop(0)
            self._set.discard(old)

    def save(self) -> None:
        """現在の既読集合をファイルへ書く (tmp + rename の原子的書き込み)。"""
        if not self._file_path:
            return
        try:
            path = Path(self._file_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = f"{self._file_path}.tmp"
            Path(tmp).write_text(json.dumps(self._ids, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._file_path)
        except Exception:
            # ⚠️ 永続化に失敗してもメモリ上の既読は効く
            return


def _fetch_text_default(url: str) -> str:
    """既定の取得 (core の fetch_text。User-Agent + 15秒、Node 版と同じ作法)。"""
    return _core_fetch_text(url, label="気象庁")


# ------------------------------------------
# 📡 JMA XML ソース (状態を持つサービスクラス)
# ------------------------------------------
@dataclass
class JmaXmlPollResult:
    """フィード1回分のポーリング結果。"""

    # 📥 イベント型ドメインの下書き (flood / tornado / record-rain /
    # linear-rain / volcano / quake-advisory / weather-info /
    # marine-warning / marine-forecast / forecast / outlook /
    # quake (遠地地震に関する情報))
    drafts: list[JmaXmlDraft] = field(default_factory=list)
    # 🏔️ 土砂災害警戒情報の有効集合の下書き
    sediment_drafts: list[SedimentDraft] = field(default_factory=list)
    # 🏔️ 土砂: 取得・変換に成功した電文があった都道府県 (差分のスコープ)
    sediment_prefs: list[str] = field(default_factory=list)
    # ⚠️ 警報・注意報の有効集合の下書き
    warning_drafts: list[WarningDraft] = field(default_factory=list)
    # ⚠️ 警報: 取得・変換に成功した電文があった官署 (差分のスコープ)
    warning_office_codes: list[str] = field(default_factory=list)
    # ⚠️ 警報: この回に変換できた警報電文のうち最新の発表日時
    warning_newest_report_datetime: str | None = None
    # 🔢 本文取得を試みた新規 entry 数
    fetched_entries: int = 0
    # ❌ 本文取得・変換に失敗した entry (既読にしていないため再試行される)
    failures: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "drafts": [d.to_dict() for d in self.drafts],
            "sedimentDrafts": [d.to_dict() for d in self.sediment_drafts],
            "sedimentPrefs": list(self.sediment_prefs),
            "warningDrafts": [d.to_dict() for d in self.warning_drafts],
            "warningOfficeCodes": list(self.warning_office_codes),
            "warningNewestReportDatetime": self.warning_newest_report_datetime,
            "fetchedEntries": self.fetched_entries,
            "failures": [dict(f) for f in self.failures],
        }


@dataclass
class LatestWarningSnapshot:
    """警報の初期スナップショット (長期フィードから全官署の最新電文)。"""

    drafts: list[WarningDraft] = field(default_factory=list)
    office_codes: list[str] = field(default_factory=list)
    newest_report_datetime: str | None = None
    failures: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "drafts": [d.to_dict() for d in self.drafts],
            "officeCodes": list(self.office_codes),
            "newestReportDatetime": self.newest_report_datetime,
            "failures": [dict(f) for f in self.failures],
        }


def _telegram_common_readable(xml: str) -> bool:
    """電文の共通部 (発表日時・発表官署) が読めるかどうか。"""
    t = parse_telegram_parts(xml)
    return (
        t is not None
        and bool(t.report_date_time)
        and bool(t.publishing_office or t.editorial_office)
    )


class JmaXmlSource:
    """気象庁防災情報XML のソース (既読集合の状態を持つ)。"""

    def __init__(
        self,
        *,
        seen_file_path: str | None = None,
        seen_limit: int | None = None,
        fetch_text: Callable[[str], str] | None = None,
    ):
        self._seen = JmaXmlSeenStore(
            seen_file_path,
            seen_limit if seen_limit is not None else SEEN_LIMIT_DEFAULT,
        )
        self._seen.load()
        self._fetch_text = fetch_text if fetch_text is not None else _fetch_text_default

    @property
    def seen_count(self) -> int:
        return self._seen.size

    def poll_feed(self, feed_url: str) -> JmaXmlPollResult:
        """フィード1つをポーリングする。

        フィード自体の取得に失敗した場合は例外を投げる。本文の
        取得・変換に失敗した entry は既読にせず failures に記録する。
        """
        feed_xml = self._fetch_text(feed_url)
        entries = parse_feed_entries(feed_xml)
        result = JmaXmlPollResult()
        # 📌 対象コードの未読 entry だけを、古い順に処理する
        targets = sorted(
            (
                e
                for e in entries
                if classify_data_code(e.code) is not None and not self._seen.has(e.id)
            ),
            key=lambda e: e.updated,
        )
        seen_changed = False
        for entry in targets:
            result.fetched_entries += 1
            try:
                xml = self._fetch_text(entry.url)
            except Exception as err:
                # ❌ 本文取得に失敗した entry は既読にしない (次回再試行する)
                result.failures.append({"entryId": entry.id, "message": str(err)})
                continue
            # 🔀 変換に成功してから既読にする (判断記録 37)
            try:
                outcome = self._convert_into(entry, xml, result)
            except Exception as err:
                result.failures.append({"entryId": entry.id, "message": str(err)})
                continue
            if outcome == "failed":
                result.failures.append(
                    {
                        "entryId": entry.id,
                        "message": "電文を変換できませんでした (形式変更の疑い)",
                    }
                )
                continue
            self._seen.mark_seen(entry.id)
            seen_changed = True
        if seen_changed:
            self._seen.save()
        return result

    def poll_all(self, feed_urls: list[str]) -> JmaXmlPollResult:
        """複数フィードをポーリングして結果を統合する。"""
        merged = JmaXmlPollResult()
        for url in feed_urls:
            r = self.poll_feed(url)
            merged.drafts.extend(r.drafts)
            merged.sediment_drafts.extend(r.sediment_drafts)
            for p in r.sediment_prefs:
                if p not in merged.sediment_prefs:
                    merged.sediment_prefs.append(p)
            merged.warning_drafts.extend(r.warning_drafts)
            for o in r.warning_office_codes:
                if o not in merged.warning_office_codes:
                    merged.warning_office_codes.append(o)
            if r.warning_newest_report_datetime and (
                not merged.warning_newest_report_datetime
                or r.warning_newest_report_datetime > merged.warning_newest_report_datetime
            ):
                merged.warning_newest_report_datetime = r.warning_newest_report_datetime
            merged.fetched_entries += r.fetched_entries
            merged.failures.extend(r.failures)
        return merged

    def _convert_into(self, entry, xml: str, result: JmaXmlPollResult) -> str:
        """取得済み電文を分類に応じて変換し、結果へ振り分ける。

        戻り値は既読化の判断 (判断記録 37): "converted" (変換できた) /
        "ignored" (共通部は読めるが意図的に対象外) / "failed"
        (必須構造が読めなかった。既読にせず再試行する)。
        """
        cls = classify_data_code(entry.code)
        if cls == "flood":
            d = parse_flood_telegram(xml)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "sediment":
            s = parse_sediment_telegram(xml)
            if s is None:
                return "failed"
            result.sediment_drafts.extend(s.drafts)
            if s.pref_name not in result.sediment_prefs:
                result.sediment_prefs.append(s.pref_name)
            return "converted"
        if cls == "tornado":
            d = parse_tornado_telegram(xml, entry.code)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "record-rain":
            d = parse_record_rain_telegram(xml)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "linear-rain-candidate":
            # 📌 顕著な大雨に関する情報は linear-rain が優先する。
            # どちらにもならないもの (定常の気象解説情報) は意図的な
            # 対象外のため "ignored"。共通部すら読めない電文は "failed"
            linear = parse_linear_rain_telegram(xml)
            if linear is not None:
                result.drafts.append(linear)
                return "converted"
            weather = parse_weather_info_telegram(xml)
            if weather is not None:
                result.drafts.append(weather)
                return "converted"
            return "ignored" if _telegram_common_readable(xml) else "failed"
        if cls == "volcano":
            d = parse_volcano_telegram(xml, entry.code)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "quake-advisory":
            d = parse_quake_advisory_telegram(xml, entry.code)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "distant-quake":
            d = parse_distant_quake_telegram(xml)
            if d is not None:
                result.drafts.append(d)
                return "converted"
            # 📌 VXSE53 は国内の震源・震度に関する情報と共通コード。
            # Head 標題が遠地でない電文は意図的な対象外 (国内地震は
            # P2P / DMDSS 経路が担う) のため既読にする。遠地電文
            # なのに変換できない場合と、共通部すら読めない電文は
            # 形式異常として既読にせず再試行させる (判断記録 3.13)
            t = parse_telegram_parts(xml)
            if (
                t is not None
                and t.head_title != "遠地地震に関する情報"
                and _telegram_common_readable(xml)
            ):
                return "ignored"
            return "failed"
        if cls == "marine-warning":
            d = parse_marine_warning_telegram(xml, entry.code)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "marine-forecast":
            d = parse_marine_forecast_telegram(xml, entry.code)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "forecast":
            d = parse_forecast_telegram(xml, entry.code)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "outlook":
            d = parse_outlook_telegram(xml, entry.code)
            if d is None:
                return "failed"
            result.drafts.append(d)
            return "converted"
        if cls == "warning":
            # 🏢 官署コードは電文本文に無いため、ファイル名末尾から取る
            office_code = extract_office_code(entry.url)
            if not office_code:
                return "failed"
            w = parse_warning_telegram(xml, office_code)
            if w is None:
                return "failed"
            result.warning_drafts.extend(w.drafts)
            if w.office_code not in result.warning_office_codes:
                result.warning_office_codes.append(w.office_code)
            if (
                not result.warning_newest_report_datetime
                or w.report_datetime > result.warning_newest_report_datetime
            ):
                result.warning_newest_report_datetime = w.report_datetime
            return "converted"
        return "ignored"

    def poll_latest_warning_snapshot(
        self,
        feed_url: str = JMA_XML_EXTRA_L_FEED_URL,
        concurrency: int = 8,
    ) -> LatestWarningSnapshot:
        """警報の初期スナップショット: 長期フィードから全官署の最新
        VPWW53 を1件ずつ集める (判断記録 18)。

        📌 Python 版は直列に取得する (concurrency は Node 版との
        互換のために受け取るだけで使わない)。フィード自体の取得に
        失敗した場合は例外を投げる。個別の失敗はその官署だけを
        failures に記録し、既読にもしない (判断記録 37)。
        """
        feed_xml = self._fetch_text(feed_url)
        # 🏢 官署ごとに最新の1件だけを選ぶ (ファイル名で比較)
        latest: dict[str, object] = {}
        for entry in parse_feed_entries(feed_xml):
            if entry.code != "VPWW53":
                continue
            office_code = extract_office_code(entry.url)
            if not office_code:
                continue
            prev = latest.get(office_code)
            if prev is None or entry.url > prev.url:  # type: ignore[attr-defined]
                latest[office_code] = entry
        drafts: list[WarningDraft] = []
        office_codes: list[str] = []
        failures: list[dict[str, str]] = []
        newest_report_datetime: str | None = None
        seen_changed = False
        for office_code, entry in latest.items():
            try:
                xml = self._fetch_text(entry.url)  # type: ignore[attr-defined]
                w = parse_warning_telegram(xml, office_code)
                if w is None:
                    # ❌ 変換できない電文は既読にしない (判断記録 37)
                    failures.append(
                        {"officeCode": office_code, "message": "警報電文を変換できませんでした"}
                    )
                    continue
                # ✅ 定常ポーリングと同じく、変換できてから既読にする
                self._seen.mark_seen(entry.id)  # type: ignore[attr-defined]
                seen_changed = True
                drafts.extend(w.drafts)
                office_codes.append(office_code)
                if not newest_report_datetime or w.report_datetime > newest_report_datetime:
                    newest_report_datetime = w.report_datetime
            except Exception as err:
                failures.append({"officeCode": office_code, "message": str(err)})
        if seen_changed:
            self._seen.save()
        return LatestWarningSnapshot(
            drafts=drafts,
            office_codes=office_codes,
            newest_report_datetime=newest_report_datetime,
            failures=failures,
        )
