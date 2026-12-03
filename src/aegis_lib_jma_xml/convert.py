"""気象庁防災情報XML の変換 (フィード分類と電文) (Python 版)。

Node 版 aegis-lib-jma-xml の convert.ts の移植。気象庁が公開する
Atom フィード (随時 / 地震火山) の entry を、リンク先 URL の
ファイル名に含まれるデータ種類コードで分類し、対象ドメインの
電文 XML (Control / Head / Body) を共通フォーマットへ変換する。
対象は電文系ドメイン: 指定河川洪水予報 (VXKO**) / 土砂災害
警戒情報 (VXWW50) / 竜巻注意情報 (VPHW50・51) / 記録的短時間
大雨情報 (VPOA50) / 顕著な大雨に関する情報 (VPZJ50・VPCJ50・
VPFJ50 の一部) / 火山系 (VFVO**) / 気象警報・注意報 (VPWW53) /
海上警報 (VPZU54・VPCU51) / 海上予報 (VPCY51) / 天気予報
(VPFD51・VPFG50・VPFW50) / 長期見通し (VPFD60・VPFD61・
VPFW60・VPAW51・VPZK50・VPCK50・VPZK70・VPCK70) /
遠地地震に関する情報 (VXSE53 のうち Head 標題で判別するもの)。
取得と既読管理は source.py の領分で、ここは純粋な変換だけを行う。
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

from aegis_lib_core import (
    XmlNode,
    child_of,
    child_text,
    descendants,
    depth_or_null,
    first_descendant,
    join_texts,
    num_or_null,
    parse_xml,
    rounded_coord_key,
    to_half_digits,
)
from aegis_lib_foreign import normalize_tsunami_kind
from aegis_lib_wolfx import format_p2p_time

from .tables import JMA_WARNING_CODES, OFFICE_PREF_NAMES, warning_severity
from .telegram import body_text_of, parse_telegram_parts
from .types import (
    FeedEntry,
    FloodDraft,
    FloodStation,
    ForecastDraft,
    LinearRainDraft,
    MarineForecastDraft,
    MarineWarningDraft,
    MarineWarningEntry,
    OutlookDraft,
    QuakeAdvisoryDraft,
    QuakeDraft,
    RecordRainDraft,
    SedimentDraft,
    SedimentTelegram,
    TornadoDraft,
    VolcanoAshfallInfo,
    VolcanoAshfallWindow,
    VolcanoDraft,
    VolcanoEruptionInfo,
    VolcanoPlumeInfo,
    WarningDraft,
    WarningEntry,
    WarningTelegram,
    WeatherInfoDraft,
)

# ------------------------------------------
# 🔑 イベントキーの識別子セグメント (判断記録 3.12、Node 版と共通)
# ------------------------------------------
def key_segment(text: str) -> str:
    """標題・区域名の ASCII コロンを全角へ寄せる (Node 版 keySegment)。"""
    return text.replace(":", "：")


def key_discriminator(title: str, areas: list[str]) -> str:
    """識別子セグメント列: 標題 → 区域 (文書順) を ":" で連結する。"""
    parts: list[str] = []
    if title:
        parts.append(key_segment(title))
    if areas:
        parts.append("、".join(key_segment(a) for a in areas))
    return ":".join(parts)


def append_discriminator(key: str, title: str, areas: list[str]) -> str:
    """キーへ識別子を末尾追加する (識別子が空ならキーは不変)。"""
    disc = key_discriminator(title, areas)
    return f"{key}:{disc}" if disc else key


# ------------------------------------------
# 📰 Atom フィードの解析と電文の分類
# ------------------------------------------
_DATA_CODE_RE = re.compile(r"_(V[A-Z]{3}[0-9]{2})_")
_DATA_CODE_FALLBACK_RE = re.compile(r"(V[A-Z]{3}[0-9]{2})")
_OFFICE_CODE_RE = re.compile(r"_([0-9]{6})\.xml$")


def extract_data_code(url: str) -> str:
    """URL のファイル名からデータ種類コードを取り出す。"""
    base = url.split("/")[-1]
    m = _DATA_CODE_RE.search(base) or _DATA_CODE_FALLBACK_RE.search(base)
    return m.group(1) if m else ""


def extract_office_code(url: str) -> str:
    """URL のファイル名から発表官署コード (末尾の6桁) を取り出す。"""
    base = url.split("/")[-1]
    m = _OFFICE_CODE_RE.search(base)
    return m.group(1) if m else ""


def parse_feed_entries(xml: str) -> list[FeedEntry]:
    """Atom フィード XML を entry 一覧へ変換する。

    🛡️ 構造の番人 (判断記録 37): ルートが Atom フィード (feed 要素)
    でない応答は形式変更として例外にする。
    """
    root = parse_xml(xml)
    if root is None or root.name != "feed":
        raise ValueError(
            "気象庁 XML フィードを Atom フィードとして解釈できませんでした (形式変更の疑い)"
        )
    out: list[FeedEntry] = []
    for entry in descendants(root, "entry"):
        entry_id = child_text(entry, "id")
        link = child_of(entry, "link")
        href = link.attrs.get("href") if link is not None else None
        url = href if href is not None else entry_id
        if not entry_id or not url:
            continue
        out.append(
            FeedEntry(
                id=entry_id,
                title=child_text(entry, "title"),
                url=url,
                code=extract_data_code(url),
                updated=child_text(entry, "updated"),
            )
        )
    return out


# 📌 電文コード → 取り込み対象の分類。"linear-rain-candidate" は気象
# 情報電文であり、本文の標題・見出しを確認するまで取り込むか
# 決まらない
JmaXmlClass = str | None

_VXKO_RE = re.compile(r"VXKO([0-9]{2})")
_VFVO_RE = re.compile(r"VFVO[0-9]{2}")


def classify_data_code(code: str) -> JmaXmlClass:
    """データ種類コードを分類する。対象外コードは None。"""
    vxko = _VXKO_RE.fullmatch(code)
    if vxko:
        ii = int(vxko.group(1))
        return "flood" if 50 <= ii <= 89 else None
    if code == "VXWW50":
        return "sediment"
    if code in ("VPHW50", "VPHW51"):
        return "tornado"
    if code == "VPOA50":
        return "record-rain"
    if code in ("VPZJ50", "VPCJ50", "VPFJ50"):
        return "linear-rain-candidate"
    # 🌦️ 早期天候情報 (VPZI50 / VPCI50 / VPFI50) も気象情報電文の
    # 候補として同じ振り分けに乗せる
    if code in ("VPZI50", "VPCI50", "VPFI50"):
        return "linear-rain-candidate"
    if _VFVO_RE.fullmatch(code):
        return "volcano"
    # ⚠️ 警報・注意報は VPWW53 のみ (判断記録 18)
    if code == "VPWW53":
        return "warning"
    # 🌏 地震関連の臨時・解説情報
    if code in ("VYSE50", "VYSE51", "VYSE52", "VYSE60"):
        return "quake-advisory"
    # 🌍 遠地地震に関する情報 (地震火山フィード): 専用コードは
    # 無く、国内の震源・震度に関する情報と VXSE53 を共用する
    # (技術情報 (地震火山編) 第323号)。分類は候補として受け、
    # 変換時に Head 標題が「遠地地震に関する情報」のものだけを
    # quake 化する (判断記録 3.13)
    if code == "VXSE53":
        return "distant-quake"
    # 🚢 海上警報 (その他フィード): 全般海上警報の正は VPZU54
    # (R08 書式)。VPZU52 は旧書式 (H29) の並行配信で海上着氷
    # 警報を欠くため対象外 (判断記録 18 と同じ作法)
    if code in ("VPZU54", "VPZU53", "VPCU51"):
        return "marine-warning"
    # 🚢 海上予報 (その他フィード)
    if code == "VPCY51":
        return "marine-forecast"
    # 🌤️ 天気予報 (定時フィード)
    if code in ("VPFD51", "VPFG50", "VPFW50"):
        return "forecast"
    # 🔭 長期見通し (定時フィード)
    if code in (
        "VPFD60", "VPFD61", "VPFW60",
        "VPAW51",
        "VPZK50", "VPCK50",
        "VPZK70", "VPCK70",
    ):
        return "outlook"
    return None


# ------------------------------------------
# 🌊 指定河川洪水予報 (VXKO**) の変換
# ------------------------------------------
def flood_severity(category_code: str, category: str) -> int:
    """種別コードから重要度を決める (コード優先、読めなければ種別名)。"""
    if category_code in ("10",):
        return 0
    if category_code in ("20", "21", "22"):
        return 2
    if category_code in ("30", "31"):
        return 3
    if category_code in ("40", "41"):
        return 4
    if category_code in ("51", "53"):
        return 5
    if "発生" in category:
        return 5
    if "危険" in category:
        return 4
    if "警戒" in category:
        return 3
    if "注意" in category:
        return 2
    if "解除" in category:
        return 0
    return 1


def _flood_water_levels(body: XmlNode) -> dict[str, dict[str, str | None]]:
    """水位・流量情報から観測所ごとの現況水位を取り出す。"""
    out: dict[str, dict[str, str | None]] = {}
    for tsi in descendants(body, "TimeSeriesInfo"):
        current_ref: str | None = None
        for td in descendants(tsi, "TimeDefine"):
            if child_text(td, "Name") == "現況" and td.attrs.get("timeId"):
                current_ref = td.attrs["timeId"]
        for item in [c for c in tsi.children if c.name == "Item"]:
            station = child_of(item, "Station")
            name = child_text(station, "Name") if station is not None else ""
            if not name or name in out:
                continue
            levels = [
                w for w in descendants(item, "WaterLevel") if w.attrs.get("type") == "水位"
            ]
            if not levels:
                continue
            cur = next(
                (w for w in levels if current_ref is not None and w.attrs.get("refID") == current_ref),
                levels[0],
            )
            out[name] = {"level": cur.text.strip(), "condition": cur.attrs.get("condition")}
    return out


def parse_flood_telegram(xml: str) -> FloodDraft | None:
    """洪水予報電文を下書きへ変換する。必須部が読めなければ None。"""
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    area_info = next(
        (i for i in t.headline_infos if "予報区域" in i.type),
        t.headline_infos[0] if t.headline_infos else None,
    )
    area_item = area_info.items[0] if area_info is not None and area_info.items else None
    area = area_item.areas[0]["name"] if area_item is not None and area_item.areas else ""
    category = area_item.kind_name if area_item is not None else ""
    if not area or not category:
        return None
    river_info = next(
        (i for i in t.headline_infos if i.type == "指定河川洪水予報（河川）"), None
    )
    rivers = (
        list(dict.fromkeys(a["name"] for it in river_info.items for a in it.areas))
        if river_info is not None
        else []
    )
    river = rivers[0] if rivers else area
    office = t.publishing_office or t.editorial_office
    stations: list[FloodStation] = []
    seen_station: set[str] = set()
    levels = _flood_water_levels(t.body) if t.body is not None else {}
    if t.body is not None:
        for st in descendants(t.body, "Station"):
            name = child_text(st, "Name")
            if not name or name in seen_station:
                continue
            seen_station.add(name)
            lv = levels.get(name)
            stations.append(
                FloodStation(
                    name=name,
                    water_level=lv["level"] if lv is not None else None,
                    condition=lv["condition"] if lv is not None else None,
                )
            )
    category_code = area_item.kind_code if area_item is not None else ""
    return FloodDraft(
        key=f"flood:{office}:{river}:{area}",
        office=office,
        river=river,
        rivers=rivers if rivers else [river],
        area=area,
        category=category,
        category_code=category_code,
        severity=flood_severity(category_code, category),
        cancelled=category_code == "10" or re.search(r"解除$", category) is not None,
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        title=t.head_title,
        headline=t.headline_text,
        text=body_text_of(t.body),
        stations=stations,
    )


# ------------------------------------------
# 🏔️ 土砂災害警戒情報 (VXWW50) の変換
# ------------------------------------------
def parse_sediment_telegram(xml: str) -> SedimentTelegram | None:
    """土砂災害警戒情報の電文を、有効集合の下書き一覧 + スコープへ変換する。"""
    t = parse_telegram_parts(xml)
    if t is None or t.body is None or not t.report_date_time:
        return None
    target_area = first_descendant(t.body, "TargetArea")
    pref_name = child_text(target_area, "Name") if target_area is not None else ""
    if not pref_name:
        return None
    warning = first_descendant(t.body, "Warning")
    drafts: list[SedimentDraft] = []
    if warning is not None:
        for item in [c for c in warning.children if c.name == "Item"]:
            kind = child_of(item, "Kind")
            kind_name = child_text(kind, "Name") if kind is not None else ""
            if kind_name != "警戒":  # 📌 警戒中のみが有効集合の要素
                continue
            area_node = child_of(item, "Area")
            city_name = child_text(area_node, "Name") if area_node is not None else ""
            if not city_name:
                continue
            city_code = (
                child_text(area_node, "Code").strip() if area_node is not None else ""
            )
            drafts.append(
                SedimentDraft(
                    key=f"sediment:{pref_name}:{city_name}",
                    pref_name=pref_name,
                    city_name=city_name,
                    city_code=city_code,
                    report_datetime=t.report_date_time,
                    time=t.report_date_time,
                    headline=t.headline_text,
                    released=False,
                )
            )
    return SedimentTelegram(pref_name=pref_name, drafts=drafts)


# ------------------------------------------
# ⚠️ 気象警報・注意報 (VPWW53) の変換
# ------------------------------------------
def parse_warning_telegram(xml: str, office_code: str) -> WarningTelegram | None:
    """警報・注意報の電文を、官署単位の有効集合の下書き一覧へ変換する。"""
    t = parse_telegram_parts(xml)
    if t is None or t.body is None or not t.report_date_time:
        return None
    # 📌 一次細分区域のブロックだけが対象
    primary = next(
        (
            w
            for w in [c for c in t.body.children if c.name == "Warning"]
            if "一次細分区域等" in (w.attrs.get("type") or "")
        ),
        None,
    )
    if primary is None:
        return None
    pref_name = OFFICE_PREF_NAMES.get(office_code, "")
    drafts: list[WarningDraft] = []
    for item in [c for c in primary.children if c.name == "Item"]:
        area_node = child_of(item, "Area")
        area_code = child_text(area_node, "Code") if area_node is not None else ""
        if not area_code:
            continue
        found: dict[str, WarningEntry] = {}
        for kind_node in [c for c in item.children if c.name == "Kind"]:
            code = child_text(kind_node, "Code")
            # 📌 Code を持たない Kind は「発表警報・注意報はなし」の表明のみ
            if not code:
                continue
            status = child_text(kind_node, "Status")
            if status in ("解除", "発表警報・注意報はなし"):
                continue
            name = (
                child_text(kind_node, "Name")
                or JMA_WARNING_CODES.get(code)
                or f"その他の警報・注意報（コード{code}）"
            )
            entry = WarningEntry(
                code=code, name=name, status=status, severity=warning_severity(code, name)
            )
            prev = found.get(name)
            if prev is None or entry.severity > prev.severity:
                found[name] = entry
        if not found:  # 📌 有効な種別が残らない区域は下書きにしない
            continue
        warnings = sorted(found.values(), key=lambda w: (-w.severity, w.name))
        area_name = child_text(area_node, "Name") if area_node is not None else ""
        drafts.append(
            WarningDraft(
                key=f"warning:{office_code}:{area_code}",
                office_code=office_code,
                pref_name=pref_name,
                area_code=area_code,
                area_name=area_name or f"区域 {area_code}",
                report_datetime=t.report_date_time,
                headline=t.headline_text,
                warnings=warnings,
                max_severity=max((w.severity for w in warnings), default=0),
                time=t.report_date_time,
                released=False,
            )
        )
    return WarningTelegram(
        office_code=office_code, report_datetime=t.report_date_time, drafts=drafts
    )


# ------------------------------------------
# 🌪️ 竜巻注意情報 (VPHW50 / VPHW51) の変換
# ------------------------------------------
def _headline_areas(t) -> list[str]:
    """Headline の最初の Information の Areas 名 (重複排除)。"""
    if not t.headline_infos:
        return []
    return list(
        dict.fromkeys(a["name"] for it in t.headline_infos[0].items for a in it.areas)
    )


def parse_tornado_telegram(xml: str, code: str) -> TornadoDraft | None:
    """竜巻注意情報の電文を下書きへ変換する。"""
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    # 🏢 実編集官署である EditorialOffice を軸にする
    office = t.editorial_office or t.publishing_office
    if not office:
        return None
    return TornadoDraft(
        # 📌 識別子は Head 標題 + 対象区域 (判断記録 3.12)。Head
        # 標題は VPHW50 / VPHW51 で同一のため従来どおり統合される
        key=append_discriminator(
            f"tornado:{office}:{t.report_date_time}", t.head_title, _headline_areas(t)
        ),
        office=office,
        areas=_headline_areas(t),
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        valid_until=t.valid_date_time,
        headline=t.headline_text,
        text=body_text_of(t.body),
        # 👀 目撃情報付きはコード VPHW51 (標題にも「目撃情報付き」が入る)
        witnessed=code == "VPHW51" or "目撃" in t.control_title,
    )


# ------------------------------------------
# 🌧️ 記録的短時間大雨情報 (VPOA50) の変換
# ------------------------------------------
_RECORD_RAIN_RE = re.compile(r"([^\s　]+?)で(約)?([０-９0-9]+)\s*ミリ")


def parse_record_rain_telegram(xml: str) -> RecordRainDraft | None:
    """記録的短時間大雨情報の電文を下書きへ変換する。"""
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    office = t.editorial_office or t.publishing_office
    if not office:
        return None
    station: str | None = None
    rainfall_mm: float | None = None
    rainfall_label: str | None = None
    rainfall_type: str | None = None
    m = _RECORD_RAIN_RE.search(t.headline_text)
    if m:
        station = m.group(1)
        rainfall_mm = float(to_half_digits(m.group(3)))
        if not math.isfinite(rainfall_mm):
            rainfall_mm = None
        rainfall_label = f"{m.group(2) or ''}{m.group(3)}ミリ"
        rainfall_type = (
            "analysis" if (station.endswith("付近") or m.group(2)) else "observed"
        )
    return RecordRainDraft(
        # 📌 識別子は Head 標題 + 対象区域 (判断記録 3.12)
        key=append_discriminator(
            f"record-rain:{office}:{t.report_date_time}", t.head_title, _headline_areas(t)
        ),
        office=office,
        areas=_headline_areas(t),
        station=station,
        rainfall_mm=rainfall_mm,
        rainfall_label=rainfall_label,
        rainfall_type=rainfall_type,  # type: ignore[arg-type]
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        headline=t.headline_text,
        text=body_text_of(t.body),
    )


# ------------------------------------------
# 🌧️ 顕著な大雨に関する情報 (線状降水帯) の変換
# ------------------------------------------
def parse_linear_rain_telegram(xml: str) -> LinearRainDraft | None:
    """気象情報電文のうち顕著な大雨に関するものだけを変換する。"""
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    if "顕著な大雨" not in t.head_title and "顕著な大雨に関する" not in t.headline_text:
        return None
    office = t.publishing_office or t.editorial_office
    if not office:
        return None
    return LinearRainDraft(
        # 📌 識別子は Head 標題 + 対象区域 (判断記録 3.12)
        key=append_discriminator(
            f"linear-rain:{office}:{t.report_date_time}", t.head_title, _headline_areas(t)
        ),
        office=office,
        title=t.head_title,
        areas=_headline_areas(t),
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        headline=t.headline_text,
        text=body_text_of(t.body),
    )


# ------------------------------------------
# 🌦️ 気象情報 (顕著な大雨以外) の変換 → weather-info
# ------------------------------------------
def weather_info_category(title: str) -> str:
    """標題から気象情報の分類を導出する。"""
    if "早期天候" in title:
        return "早期天候"
    if "大雪" in title or "暴風雪" in title:
        return "大雪・暴風雪"
    if "台風第" in title:
        return "台風"
    if "大雨" in title:
        return "大雨"
    if "高温" in title:
        return "高温"
    if "低温" in title:
        return "低温"
    if "少雨" in title:
        return "少雨"
    return "その他"


def parse_weather_info_telegram(xml: str) -> WeatherInfoDraft | None:
    """気象情報電文を weather-info として変換する (定常解説は対象外)。"""
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    # 📌 定常解説 (気象解説情報) は意図的に対象外とする
    if "気象解説情報" in t.head_title:
        return None
    office = t.publishing_office or t.editorial_office
    if not office:
        return None
    return WeatherInfoDraft(
        # 📌 識別子は Head 標題 + 対象区域 (判断記録 3.12)
        key=append_discriminator(
            f"weather-info:{office}:{t.report_date_time}", t.head_title, _headline_areas(t)
        ),
        office=office,
        title=t.head_title,
        category=weather_info_category(t.head_title),  # type: ignore[arg-type]
        areas=_headline_areas(t),
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        headline=t.headline_text,
        text=body_text_of(t.body),
    )


# ------------------------------------------
# 🌏 地震関連の臨時・解説情報 (VYSE50〜52 / VYSE60) の変換
# ------------------------------------------
def quake_advisory_category_of(code: str) -> str | None:
    """電文コードから地震解説情報の系統を返す。対象外は None。"""
    if code == "VYSE50":
        return "nankai-temporary"
    if code in ("VYSE51", "VYSE52"):
        return "nankai-commentary"
    if code == "VYSE60":
        return "hokkaido-sanriku"
    return None


# 📌 臨時情報のキーワード候補 (標題の表記そのまま)
QUAKE_ADVISORY_KEYWORDS = ("巨大地震警戒", "巨大地震注意", "調査中", "調査終了")


def parse_quake_advisory_telegram(xml: str, code: str) -> QuakeAdvisoryDraft | None:
    """地震関連の臨時・解説情報の電文を下書きへ変換する。"""
    category = quake_advisory_category_of(code)
    if category is None:
        return None
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    office = t.publishing_office or t.editorial_office
    if not office:
        return None
    # 📌 キーワードは VYSE50 の標題に含まれる場合だけ抽出する
    keyword: str | None = None
    if code == "VYSE50":
        keyword = next(
            (k for k in QUAKE_ADVISORY_KEYWORDS if k in t.head_title or k in t.control_title),
            None,
        )
    return QuakeAdvisoryDraft(
        # 📌 識別子は電文コード (判断記録 3.12)。category では
        # VYSE51 と VYSE52 が区別できないためコード自体を使う
        key=f"quake-advisory:{office}:{t.report_date_time}:{code}",
        category=category,
        keyword=keyword,
        office=office,
        title=t.head_title,
        headline=t.headline_text,
        text=body_text_of(t.body),
        report_datetime=t.report_date_time,
        time=t.report_date_time,
    )


# ------------------------------------------
# 🌋 火山系 (VFVO**) の変換
# ------------------------------------------
def volcano_category(control_title: str, code: str) -> str:
    """分類は Control/Title を正とし、読めない場合はコードで補う。"""
    if "噴火速報" in control_title:
        return "噴火速報"
    if "噴火警報" in control_title or "噴火予報" in control_title:
        return "噴火警報・予報"
    if "降灰予報" in control_title:
        return "降灰予報"
    if "解説情報" in control_title:
        return "解説情報"
    if "観測報" in control_title:
        return "観測報"
    if "推定噴煙流向報" in control_title:
        return "推定噴煙流向報"
    return {
        "VFVO56": "噴火速報",
        "VFVO50": "噴火警報・予報",
        "VFVO53": "降灰予報",
        "VFVO54": "降灰予報",
        "VFVO55": "降灰予報",
        "VFVO51": "解説情報",
        "VFVO52": "観測報",
        "VFVO60": "推定噴煙流向報",
    }.get(code, "その他")


_LEVEL_RE = re.compile(r"レベル\s*([1-5１-５])\s*(?:（([^）]+)）)?")


def _volcano_level(
    body: XmlNode | None, headline: str, title: str
) -> tuple[int | None, str | None]:
    """噴火警戒レベルを抽出する (Kind 名 → 見出し → 標題の順)。"""
    if body is not None:
        for kind in descendants(body, "Kind"):
            m = _LEVEL_RE.search(child_text(kind, "Name"))
            if m:
                return int(to_half_digits(m.group(1))), m.group(2)
    m = _LEVEL_RE.search(headline) or _LEVEL_RE.search(title)
    if m:
        return int(to_half_digits(m.group(1))), m.group(2)
    return None, None


def _round4(v: float) -> float:
    """JS の Math.round(v * 10000) / 10000 の再現 (小数4桁)。"""
    return math.floor(v * 10000 + 0.5) / 10000


_ISO6709_RE = re.compile(
    r"([+-])([0-9]+(?:\.[0-9]+)?)([+-])([0-9]+(?:\.[0-9]+)?)(?:[+-][0-9]+(?:\.[0-9]+)?)?/?"
)


def parse_iso6709_coordinate(text: str) -> dict[str, float] | None:
    """ISO 6709 形式の座標表記を10進数の緯度経度へ変換する。"""
    m = _ISO6709_RE.fullmatch((text or "").strip())
    if m is None:
        return None

    def to_decimal(sign: str, digits: str) -> float | None:
        dot = digits.find(".")
        int_part = digits[:dot] if dot >= 0 else digits
        frac_part = digits[dot:] if dot >= 0 else ""
        if len(int_part) < 3:
            return None
        deg = int(int_part[:-2])
        minutes = float(int_part[-2:] + frac_part)
        if not math.isfinite(deg) or not math.isfinite(minutes) or minutes >= 60:
            return None
        v = deg + minutes / 60
        return -v if sign == "-" else v

    lat = to_decimal(m.group(1), m.group(2))
    lon = to_decimal(m.group(3), m.group(4))
    if lat is None or lon is None:
        return None
    if lat < -90 or lat > 90 or lon < -180 or lon > 180:
        return None
    return {"lat": _round4(lat), "lon": _round4(lon)}


def _volcano_eruption(body: XmlNode) -> VolcanoEruptionInfo | None:
    """噴火の構造化詳細 (噴火時刻・火口名) を VolcanoInfo から取る。"""
    times = descendants(body, "EventDateTime")
    craters = descendants(body, "CraterName")
    time = times[0].text.strip() if times else ""
    crater_name = craters[0].text.strip() if craters else ""
    if time == "" and crater_name == "":
        return None
    return VolcanoEruptionInfo(
        time=time if time != "" else None,
        crater_name=crater_name if crater_name != "" else None,
    )


def _volcano_plume(body: XmlNode) -> dict | None:
    """噴煙の構造化詳細を ColorPlume から取る (本文組み立て用の原文つき)。"""
    directions = descendants(body, "PlumeDirection")
    direction = directions[0] if directions else None
    direction_text = (
        (direction.text.strip() if direction is not None else "")
        or (direction.attrs.get("description", "").strip() if direction is not None else "")
    )
    heights = descendants(body, "PlumeHeightAboveCrater")
    height = heights[0] if heights else None
    height_text = ""
    if height is not None:
        height_text = height.attrs.get("description", "").strip() or (
            f"{height.text.strip()}{height.attrs.get('unit', '').strip()}"
            if height.text.strip()
            else ""
        )
    height_raw = height.text.strip() if height is not None else ""
    height_m = float(height_raw) if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", height_raw) else None
    if direction_text == "" and height_text == "":
        return None
    return {
        "direction": direction_text if direction_text != "" else None,
        "heightAboveCraterM": height_m,
        "heightText": height_text,
    }


_ERUPTION_TIME_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2})")


def _plume_direction_text(body: XmlNode) -> str:
    """推定噴煙流向報 (VFVO60) の本文を構造化要素から組み立てる (判断記録 19)。"""
    lines: list[str] = []
    eruption = _volcano_eruption(body)
    m = _ERUPTION_TIME_RE.match(eruption.time) if eruption is not None and eruption.time else None
    if m:
        lines.append(
            f"噴火日時：{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日{m.group(4)}時{m.group(5)}分"
        )
    if eruption is not None and eruption.crater_name:
        lines.append(f"火口：{eruption.crater_name}")
    plume = _volcano_plume(body)
    if plume is not None and plume["direction"]:
        lines.append(f"噴煙の流向：{plume['direction']}")
    if plume is not None and plume["heightText"]:
        lines.append(f"噴煙高度：{plume['heightText']}")
    return "\n".join(lines)


_ASH_POINT_RE = re.compile(r"([+-][0-9]+(?:\.[0-9]+)?)([+-][0-9]+(?:\.[0-9]+)?)")


def parse_ashfall_polygon(text: str) -> list[dict[str, float]]:
    """降灰範囲ポリゴン (jmx_eb:Polygon) を頂点列へ変換する。"""
    points: list[dict[str, float]] = []
    for token in (text or "").split("/"):
        m = _ASH_POINT_RE.fullmatch(token.strip())
        if m is None:
            continue
        lat = float(m.group(1))
        lon = float(m.group(2))
        if not math.isfinite(lat) or not math.isfinite(lon):
            continue
        if lat < -90 or lat > 90 or lon < -180 or lon > 180:
            continue
        points.append({"lat": _round4(lat), "lon": _round4(lon)})
    return points if len(points) >= 3 else []


def _number_or_null(s: str) -> float | None:
    t = to_half_digits(s).strip()
    return float(t) if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", t) else None


def _volcano_ashfall(body: XmlNode) -> VolcanoAshfallInfo | None:
    """降灰予報 (VFVO53 系) の構造化詳細を AshInfos から取る (判断記録 21)。"""
    windows: list[VolcanoAshfallWindow] = []
    ejecta_distance_km: float | None = None
    ejecta_size_cm: float | None = None
    for ash_info in descendants(body, "AshInfo"):
        start_time = child_text(ash_info, "StartTime")
        end_time = child_text(ash_info, "EndTime")
        for item in [c for c in ash_info.children if c.name == "Item"]:
            kind_node = child_of(item, "Kind")
            kind_name = child_text(kind_node if kind_node is not None else item, "Name")
            prop = first_descendant(item, "Property")
            if prop is None:
                continue
            if kind_name == "降灰":
                polygon_node = first_descendant(prop, "Polygon")
                polygon = (
                    parse_ashfall_polygon(polygon_node.text) if polygon_node is not None else []
                )
                if not polygon:
                    continue
                direction_node = first_descendant(prop, "PlumeDirection")
                direction_text = (
                    (direction_node.text.strip() if direction_node is not None else "")
                    or (
                        direction_node.attrs.get("description", "").strip()
                        if direction_node is not None
                        else ""
                    )
                )
                areas: list[str] = []
                for areas_node in [c for c in item.children if c.name == "Areas"]:
                    for a in [c for c in areas_node.children if c.name == "Area"]:
                        nm = child_text(a, "Name")
                        if nm and nm not in areas:
                            areas.append(nm)
                windows.append(
                    VolcanoAshfallWindow(
                        start_time=start_time,
                        end_time=end_time,
                        polygon=polygon,
                        direction=direction_text if direction_text != "" else None,
                        distance_km=_number_or_null(child_text(prop, "Distance")),
                        areas=areas,
                    )
                )
            elif kind_name == "小さな噴石の落下":
                d = _number_or_null(child_text(prop, "Distance"))
                if d is not None:
                    ejecta_distance_km = max(ejecta_distance_km or 0, d)
                size = _number_or_null(child_text(prop, "Size"))
                if size is not None and ejecta_size_cm is None:
                    ejecta_size_cm = size
    if not windows and ejecta_distance_km is None:
        return None
    return VolcanoAshfallInfo(
        windows=windows,
        ejecta_distance_km=ejecta_distance_km,
        ejecta_size_cm=ejecta_size_cm,
    )


def parse_volcano_telegram(xml: str, code: str) -> VolcanoDraft | None:
    """火山系電文を下書きへ変換する。火山名が読めなければ None。"""
    t = parse_telegram_parts(xml)
    if t is None or t.body is None or not t.report_date_time:
        return None
    # 🌋 火山名は Areas (codeType="火山名") の Area が正本 (判断記録 15)
    volcano_name = ""
    volcano_code: str | None = None
    lat: float | None = None
    lon: float | None = None
    city_areas: list[str] = []
    for areas_node in descendants(t.body, "Areas"):
        code_type = areas_node.attrs.get("codeType", "")
        area_nodes = [c for c in areas_node.children if c.name == "Area"]
        names = [n for n in (child_text(a, "Name") for a in area_nodes) if n]
        if code_type == "火山名" and not volcano_name and names:
            volcano_name = names[0]
            area_node = next(
                (a for a in area_nodes if child_text(a, "Name") == volcano_name),
                area_nodes[0],
            )
            code_text = child_text(area_node, "Code").strip()
            volcano_code = code_text if code_text != "" else None
            # 📍 火口座標があれば優先し、無ければ火山の代表座標へ
            crater = child_text(area_node, "CraterCoordinate").strip()
            representative = child_text(area_node, "Coordinate").strip()
            coord = (
                parse_iso6709_coordinate(crater) if crater != "" else None
            ) or (
                parse_iso6709_coordinate(representative) if representative != "" else None
            )
            if coord is not None:
                lat = coord["lat"]
                lon = coord["lon"]
        if "市町村" in code_type:
            for nm in names:
                if nm not in city_areas:
                    city_areas.append(nm)
    if not volcano_name:
        return None
    level, level_name = _volcano_level(t.body, t.headline_text, t.head_title)
    text_parts = [
        *descendants(t.body, "Text"),
        *descendants(t.body, "VolcanoHeadline"),
        *descendants(t.body, "VolcanoActivity"),
        *descendants(t.body, "VolcanoPrevention"),
        *descendants(t.body, "OtherObservation"),
    ]
    category = volcano_category(t.control_title, code)
    prose_text = join_texts(text_parts)
    # 🌋 構造化詳細 (判断記録 21)。噴煙は推定噴煙流向報のみ、降灰範囲は降灰予報のみ
    plume_info = _volcano_plume(t.body) if category == "推定噴煙流向報" else None
    return VolcanoDraft(
        key=f"volcano:{volcano_name}:{category}:{t.report_date_time}",
        volcano_name=volcano_name,
        volcano_code=volcano_code,
        lat=lat,
        lon=lon,
        category=category,  # type: ignore[arg-type]
        level=level,
        level_name=level_name,
        areas=[a for a in city_areas if a != volcano_name],
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        title=t.head_title,
        headline=t.headline_text,
        # 📌 推定噴煙流向報は散文を持たないため、散文が空なら構造化
        # 要素から本文を組み立てる (判断記録 19)
        text=(
            prose_text
            if prose_text != ""
            else (_plume_direction_text(t.body) if category == "推定噴煙流向報" else "")
        ),
        plume=(
            VolcanoPlumeInfo(
                direction=plume_info["direction"],
                height_above_crater_m=plume_info["heightAboveCraterM"],
            )
            if plume_info is not None
            else None
        ),
        eruption=_volcano_eruption(t.body),
        ashfall=_volcano_ashfall(t.body) if category == "降灰予報" else None,
    )


# ------------------------------------------
# 🚢 海上警報 (VPZU54 / VPZU53 / VPCU51) の変換
# ------------------------------------------
def marine_warning_category_of(code: str) -> str | None:
    """電文コードから海上警報の系統を返す。対象外は None。"""
    if code in ("VPZU54", "VPZU53"):
        return "general"
    if code == "VPCU51":
        return "local"
    return None


def marine_warning_headline(entries: list[MarineWarningEntry], fallback: str) -> str:
    """海上警報の見出しを生成する (種別ごとに海域を文書順に統合)。"""
    if not entries:
        return fallback
    by_name: dict[str, list[str]] = {}
    for e in entries:
        arr = by_name.setdefault(e.name, [])
        for a in e.areas:
            if a not in arr:
                arr.append(a)
    return "、".join(
        f"{name}（{'、'.join(areas)}）" if areas else name
        for name, areas in by_name.items()
    )


def parse_marine_warning_telegram(xml: str, code: str) -> MarineWarningDraft | None:
    """海上警報の電文を下書きへ変換する。必須部が読めなければ None。"""
    category = marine_warning_category_of(code)
    if category is None:
        return None
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    # 🏢 実発表官署は編集官署 (竜巻と同じ作法)
    office = t.editorial_office or t.publishing_office
    if not office:
        return None
    warnings: list[MarineWarningEntry] = []
    for info in t.headline_infos:
        for item in info.items:
            if not item.kind_name:
                continue
            warnings.append(
                MarineWarningEntry(
                    name=item.kind_name,
                    code=item.kind_code,
                    areas=[a["name"] for a in item.areas],
                )
            )
    areas: list[str] = []
    for w in warnings:
        for a in w.areas:
            if a not in areas:
                areas.append(a)
    return MarineWarningDraft(
        # 📌 識別子は Head 標題 + 警報対象海域 (判断記録 3.12)
        key=append_discriminator(
            f"marine-warning:{code}:{office}:{t.report_date_time}", t.head_title, areas
        ),
        category=category,
        office=office,
        title=t.head_title,
        areas=areas,
        warnings=warnings,
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        valid_until=t.valid_date_time,
        headline=marine_warning_headline(warnings, t.headline_text or t.head_title),
        text=body_text_of(t.body),
    )


# ------------------------------------------
# 📍 予報系電文の対象区域 (Body の Area 名の和集合・文書順)
# ------------------------------------------
def body_area_names(body: XmlNode | None) -> list[str]:
    """Body 内の Area 名を文書順に重複なく集める。"""
    if body is None:
        return []
    out: list[str] = []
    for area in descendants(body, "Area"):
        name = child_text(area, "Name")
        if name and name not in out:
            out.append(name)
    return out


# ------------------------------------------
# 🚢 海上予報 (VPCY51) の変換
# ------------------------------------------
def parse_marine_forecast_telegram(xml: str, code: str) -> MarineForecastDraft | None:
    """海上予報の電文を下書きへ変換する。必須部が読めなければ None。"""
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    office = t.editorial_office or t.publishing_office
    if not office:
        return None
    warnings: list[MarineWarningEntry] = []
    warning_block = (
        next((c for c in t.body.children if c.name == "Warning"), None)
        if t.body is not None
        else None
    )
    if warning_block is not None:
        for item in [c for c in warning_block.children if c.name == "Item"]:
            area_node = child_of(item, "Area")
            area_name = child_text(area_node, "Name") if area_node is not None else ""
            for kind_node in [c for c in item.children if c.name == "Kind"]:
                name = child_text(kind_node, "Name")
                if not name:
                    continue  # 「海上警報なし」の Kind は落とす
                warnings.append(
                    MarineWarningEntry(
                        name=name,
                        code=child_text(kind_node, "Code"),
                        areas=[area_name] if area_name else [],
                    )
                )
    areas = body_area_names(t.body)
    return MarineForecastDraft(
        # 📌 識別子は Head 標題 + 予報海域 (判断記録 3.12)
        key=append_discriminator(
            f"marine-forecast:{code}:{office}:{t.report_date_time}", t.head_title, areas
        ),
        office=office,
        title=t.head_title,
        areas=areas,
        warnings=warnings,
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        target_date_time=t.target_date_time,
        valid_until=t.valid_date_time,
        headline=t.headline_text or t.head_title,
        text=body_text_of(t.body),
    )


# ------------------------------------------
# 🌤️ 天気予報 (VPFD51 / VPFG50 / VPFW50) の変換
# ------------------------------------------
def forecast_category_of(code: str) -> str | None:
    """電文コードから天気予報の系統を返す。対象外は None。"""
    return {"VPFD51": "daily", "VPFG50": "overview", "VPFW50": "weekly"}.get(code)


def parse_forecast_telegram(xml: str, code: str) -> ForecastDraft | None:
    """天気予報の電文を下書きへ変換する。必須部が読めなければ None。"""
    category = forecast_category_of(code)
    if category is None:
        return None
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    office = t.editorial_office or t.publishing_office
    if not office:
        return None
    areas = body_area_names(t.body)
    return ForecastDraft(
        # 📌 識別子は Head 標題 + 対象区域 (判断記録 3.12)
        key=append_discriminator(
            f"forecast:{code}:{office}:{t.report_date_time}", t.head_title, areas
        ),
        category=category,
        office=office,
        title=t.head_title,
        areas=areas,
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        target_date_time=t.target_date_time,
        valid_until=t.valid_date_time,
        headline=t.headline_text or t.head_title,
        text=body_text_of(t.body),
    )


# ------------------------------------------
# 🔭 長期見通し (VPFD60 / VPFD61 / VPFW60 / VPAW51 / VPZK50 /
# VPCK50 / VPZK70 / VPCK70) の変換
# ------------------------------------------
def outlook_category_of(code: str) -> str | None:
    """電文コードから長期見通しの系統を返す。対象外は None。"""
    if code in ("VPFD60", "VPFD61", "VPFW60"):
        return "possibility"
    if code == "VPAW51":
        return "early-weather"
    if code in ("VPZK50", "VPCK50"):
        return "seasonal"
    if code in ("VPZK70", "VPCK70"):
        return "two-week"
    return None


def parse_outlook_telegram(xml: str, code: str) -> OutlookDraft | None:
    """長期見通しの電文を下書きへ変換する。必須部が読めなければ None。"""
    category = outlook_category_of(code)
    if category is None:
        return None
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time:
        return None
    office = t.editorial_office or t.publishing_office
    if not office:
        return None
    areas = body_area_names(t.body)
    return OutlookDraft(
        # 📌 識別子は Head 標題 + 対象区域 (判断記録 3.12)
        key=append_discriminator(
            f"outlook:{code}:{office}:{t.report_date_time}", t.head_title, areas
        ),
        category=category,
        office=office,
        title=t.head_title,
        areas=areas,
        report_datetime=t.report_date_time,
        time=t.report_date_time,
        target_date_time=t.target_date_time,
        valid_until=t.valid_date_time,
        headline=t.headline_text or t.head_title,
        text=body_text_of(t.body),
    )




# ------------------------------------------
# 🌍 遠地地震に関する情報 (VXSE53) の変換 → quake
# ------------------------------------------
# 📌 判別はコードではなく Head 標題で行う: VXSE53 は国内の
# 震源・震度に関する情報と共通コードであり、遠地電文だけが
# Head/Title = 「遠地地震に関する情報」を持つ (技術情報
# (地震火山編) 第323号 §2(1))。出力は地震の共通形
# (aegis_lib_foreign の QuakeDraft) で、フィールド規則は
# DMDSS 経路の電文変換 (aegis_lib_dmdss) にそろえる
# (判断記録 3.13)

_JST = timezone(timedelta(hours=9))

_EVENT_ID_RE = re.compile(r"^([0-9]{4})([0-9]{2})([0-9]{2})([0-9]{2})([0-9]{2})([0-9]{2})$")
_DECIMAL_NUM_RE = re.compile(r"([+-][0-9]+(?:\.[0-9]+)?)")


def _iso_to_p2p_time(iso: str) -> str:
    """ISO 8601 → P2P 表記 ("yyyy/MM/dd HH:mm:ss"、JST)。

    解釈できなければ "" (aegis_lib_dmdss の _iso_to_p2p と同じ
    規則。オフセットが無い場合は JST として解釈する)。
    """
    if not iso:
        return ""
    try:
        d = datetime.fromisoformat(iso.strip())
    except ValueError:
        return ""
    if d.tzinfo is None:
        d = d.replace(tzinfo=_JST)
    return format_p2p_time(d)


def _event_id_to_p2p_time(event_id: str) -> str:
    """JMA イベント ID (14桁) → P2P 表記の時刻。

    EventID は発生時刻そのものとは限らない (遠地電文の実例では
    検知側の時刻が入る) ため、OriginTime が読めない場合の
    予備にだけ使う。
    """
    m = _EVENT_ID_RE.match(event_id.strip())
    if not m:
        return ""
    return f"{m.group(1)}/{m.group(2)}/{m.group(3)} {m.group(4)}:{m.group(5)}:{m.group(6)}"


def parse_decimal_coordinate(text: str) -> dict | None:
    """遠地電文の震央座標を読む。

    表記は国内電文の ISO 6709 (度分連結) と違い、符号つき
    10進数度のペア ("+51.6+177.0/")。第3要素があれば深さ
    (m) として km へ直す (実電文では深さは値に含まれない
    ため通常は None)。範囲外・解釈不能は None に倒す。
    戻り値は {"lat": float, "lon": float, "depth_km": float | None}。
    """
    nums = [float(m.group(1)) for m in _DECIMAL_NUM_RE.finditer(text or "")]
    if len(nums) < 2:
        return None
    lat, lon = nums[0], nums[1]
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if lat < -90 or lat > 90 or lon < -180 or lon > 180:
        return None
    depth_km = depth_or_null(abs(nums[2]) / 1000) if len(nums) >= 3 else None
    return {"lat": lat, "lon": lon, "depth_km": depth_km}


def _comment_text_of(comments: XmlNode | None, name: str) -> str:
    """Comments 内のコメント文を取り出す (Text 子要素がある形と、
    要素自体が本文の形の両方に対応。aegis_lib_dmdss と同じ規則)。"""
    if comments is None:
        return ""
    el = child_of(comments, name)
    if el is None:
        return ""
    return child_text(el, "Text") or el.text.strip()


def tsunami_kind_from_comment(text: str) -> str:
    """津波の有無・程度を ForecastComment の定型文から判定する。

    規則は aegis_lib_dmdss の tsunami_kind_from_comment と同一
    (同じ電文が両経路から届いたとき値が食い違うと同一イベント
    の内容が分裂するため)。「若干の海面変動」は気象庁の津波
    予報 (若干の海面変動) に当たる定型文で、tsunamiKind として
    は "Forecast" に写す (判断記録 3.13)。
    """
    if not text:
        return "Unknown"
    # 📌 「若干の海面変動」の定型文にも「被害の心配はありません」が
    # 含まれるため、こちらを先に判定する
    if "若干の海面変動" in text:
        return "Forecast"
    if "心配はありません" in text:
        return "None"
    if "調査中" in text:
        return "Checking"
    if "大津波警報" in text or "津波警報" in text:
        return "Warning"
    if "津波注意報" in text:
        return "Advisory"
    return "Unknown"


def parse_distant_quake_telegram(xml: str) -> QuakeDraft | None:
    """遠地地震に関する情報の電文を quake の下書きへ変換する。

    Head 標題が「遠地地震に関する情報」でない電文 (国内の
    VXSE53) と、必須部 (発表日時・震源要素・震央地名) が
    読めない電文は None。
    """
    t = parse_telegram_parts(xml)
    if t is None or not t.report_date_time or t.body is None:
        return None
    # 🌍 判別の正は Head 標題 (Control 標題は遠地・国内とも
    # 「震源・震度に関する情報」で区別できない)
    if t.head_title != "遠地地震に関する情報":
        return None
    eq = child_of(t.body, "Earthquake")
    if eq is None:
        return None
    hypo = child_of(eq, "Hypocenter")
    area = child_of(hypo, "Area") if hypo is not None else None
    if area is None:
        return None
    # 📍 震央地名は詳細震央地名 (DetailedName) を正とする
    # (気象庁の表示名は詳細側。無ければ Name へフォールバック)
    hypocenter = child_text(area, "DetailedName") or child_text(area, "Name")
    if not hypocenter:
        return None
    coord = parse_decimal_coordinate(child_text(area, "Coordinate"))
    lat = coord["lat"] if coord else None
    lon = coord["lon"] if coord else None
    # 📌 負のマグニチュードは欠測として None にする (他経路と同じ)
    mag_el = child_of(eq, "Magnitude")
    mag_raw = num_or_null(mag_el.text.strip()) if mag_el is not None else None
    magnitude = mag_raw if mag_raw is not None and mag_raw >= 0 else None
    announced_time = _iso_to_p2p_time(t.report_date_time)
    if not announced_time:
        return None
    head = child_of(t.root, "Head")
    event_id = child_text(head, "EventID") if head is not None else ""
    origin_time = (
        _iso_to_p2p_time(child_text(eq, "OriginTime"))
        or _event_id_to_p2p_time(event_id)
        or announced_time
    )
    # 🌊 津波の評価文は Comments (複数形) の ForecastComment が
    # 正本。津波コメントは評価文と付加文 (FreeFormComment) を
    # この順に連結して原文のまま運ぶ
    comments = child_of(t.body, "Comments")
    forecast_text = _comment_text_of(comments, "ForecastComment")
    free_form_text = _comment_text_of(comments, "FreeFormComment")
    tsunami_text = "\n".join(x for x in (forecast_text, free_form_text) if x) or None
    coord_key = rounded_coord_key(lat, lon)
    return QuakeDraft(
        kind="quake",
        # 📌 同一視キーは全経路共通の規則 (座標が無い場合のみ震源名)
        key=f"551:{origin_time}|{coord_key}" if coord_key else f"551:{origin_time}|{hypocenter}",
        telegram_id=event_id,
        # 🕐 国外地震の time は発表側の時刻 (判断記録 25 の慣例)
        time=announced_time,
        announced_time=announced_time,
        origin_time=origin_time,
        hypocenter=hypocenter,
        magnitude=magnitude,
        depth_km=coord["depth_km"] if coord else None,
        # 📳 国外地震は震度観測を持たない (電文に Intensity 要素が無い)
        max_scale=-1,
        tsunami_kind=normalize_tsunami_kind(tsunami_kind_from_comment(forecast_text)),
        tsunami_text=tsunami_text,
        foreign=True,
        issue_type="Foreign",
        issue_correct=t.info_type,
        lat=lat,
        lon=lon,
        top_point=None,
        top_point_is_area=False,
        pref_scales=[],
        points=[],
    )
