"""aegis-lib-jma-xml の型: 気象庁防災情報XML 経路が出す下書きの形。

Node 版 aegis-lib-jma-xml の types.ts の移植。属性は snake_case、
to_dict() は Node 版と同一の camelCase 辞書を返す。封筒
(A2sEventBase 相当の id / source / sources / received_at /
updated_at) はハブのストアが割り当てるため下書きには含まれず、
Event クラス側にだけある。
📌 v0.2.3 で追加した遠地地震 (quake) の形は aegis_lib_foreign が
正のため、本モジュールでは定義せず QuakeDraft をそのまま使う
(aegis_lib_dmdss と同じ作法)。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from aegis_lib_foreign import QuakeDraft, QuakeEvent

VolcanoCategory = Literal[
    "噴火速報", "噴火警報・予報", "降灰予報", "解説情報", "観測報", "推定噴煙流向報", "その他"
]
QuakeAdvisoryCategory = Literal["nankai-temporary", "nankai-commentary", "hokkaido-sanriku"]
WeatherInfoCategory = Literal[
    "大雨", "大雪・暴風雪", "台風", "高温", "低温", "少雨", "早期天候", "その他"
]
# 🚢🌤️ v0.2.0 で追加した4種別の分類 (Node 版 types.ts と同一の語彙)
MarineWarningCategory = Literal["general", "local"]
ForecastCategory = Literal["daily", "overview", "weekly"]
OutlookCategory = Literal["possibility", "early-weather", "seasonal", "two-week"]


@dataclass
class FeedEntry:
    """Atom フィードの entry 1件分。"""

    # 🆔 entry の <id> (気象庁フィードでは電文 URL そのもの)
    id: str
    # 📢 entry の <title> (電文の情報名称)
    title: str
    # 🔗 電文 XML の URL
    url: str
    # 🏷️ URL のファイル名から取り出したデータ種類コード (例 VXKO50)
    code: str
    # 🕐 entry の <updated> (ISO 8601)
    updated: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "url": self.url,
            "code": self.code,
            "updated": self.updated,
        }


def _with_envelope(draft_dict: dict, env: "_EnvelopeFields") -> dict:
    """下書きの辞書へ封筒を差し込んだ Event の辞書を作る。"""
    d: dict = {
        "kind": draft_dict["kind"],
        "id": env.id,
        "key": draft_dict["key"],
        "source": env.source,
        "sources": list(env.sources),
        **{k: v for k, v in draft_dict.items() if k not in ("kind", "key")},
        "receivedAt": env.received_at,
        "updatedAt": env.updated_at,
    }
    return d


@dataclass
class _EnvelopeFields:
    id: str = ""
    source: str = ""
    sources: tuple[str, ...] = ()
    received_at: str = ""
    updated_at: str = ""


# ------------------------------------------
# ⚠️ 気象警報・注意報 (VPWW53)
# ------------------------------------------
@dataclass
class WarningEntry:
    """警報・注意報の種別1件。"""

    # ⚠️ 気象庁の警報コード (例 "14")
    code: str
    # ⚠️ 名称。コード表に無いコードは「その他の警報・注意報（コードXX）」
    name: str
    # 📌 原文の status (「継続」「発表」等)
    status: str
    # 📌 重要度: 特別警報=4 / 警報=3 / 注意報=2
    severity: int

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "name": self.name,
            "status": self.status,
            "severity": self.severity,
        }


@dataclass
class WarningDraft:
    kind: str = field(default="warning")
    key: str = ""
    office_code: str = ""
    pref_name: str = ""
    area_code: str = ""
    area_name: str = ""
    report_datetime: str = ""
    headline: str = ""
    warnings: list[WarningEntry] = field(default_factory=list)
    max_severity: int = 0
    time: str = ""
    released: bool = False

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "officeCode": self.office_code,
            "prefName": self.pref_name,
            "areaCode": self.area_code,
            "areaName": self.area_name,
            "reportDatetime": self.report_datetime,
            "headline": self.headline,
            "warnings": [w.to_dict() for w in self.warnings],
            "maxSeverity": self.max_severity,
            "time": self.time,
            "released": self.released,
        }


@dataclass
class WarningEvent(WarningDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


@dataclass
class WarningTelegram:
    """警報電文の変換結果 (完全集合型のスコープつき)。"""

    office_code: str
    report_datetime: str
    drafts: list[WarningDraft] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "officeCode": self.office_code,
            "reportDatetime": self.report_datetime,
            "drafts": [d.to_dict() for d in self.drafts],
        }


# ------------------------------------------
# 🌊 指定河川洪水予報 (VXKO**)
# ------------------------------------------
@dataclass
class FloodStation:
    """水位観測所の現況。"""

    name: str
    # 🌊 現況水位の原文。電文に水位情報が無ければ None
    water_level: str | None
    # 🌊 現況水位の condition (「上昇」等)。無ければ None
    condition: str | None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "waterLevel": self.water_level,
            "condition": self.condition,
        }


@dataclass
class FloodDraft:
    kind: str = field(default="flood")
    key: str = ""
    office: str = ""
    river: str = ""
    rivers: list[str] = field(default_factory=list)
    area: str = ""
    category: str = ""
    category_code: str = ""
    severity: int = 0
    cancelled: bool = False
    report_datetime: str = ""
    time: str = ""
    title: str = ""
    headline: str = ""
    text: str = ""
    stations: list[FloodStation] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "office": self.office,
            "river": self.river,
            "rivers": list(self.rivers),
            "area": self.area,
            "category": self.category,
            "categoryCode": self.category_code,
            "severity": self.severity,
            "cancelled": self.cancelled,
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "title": self.title,
            "headline": self.headline,
            "text": self.text,
            "stations": [s.to_dict() for s in self.stations],
        }


@dataclass
class FloodEvent(FloodDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🏔️ 土砂災害警戒情報 (VXWW50)
# ------------------------------------------
@dataclass
class SedimentDraft:
    kind: str = field(default="sediment")
    key: str = ""
    pref_name: str = ""
    city_name: str = ""
    # 📍 市町村コード (電文の Area/Code の原文)。読めなければ ""
    city_code: str = ""
    report_datetime: str = ""
    time: str = ""
    headline: str = ""
    released: bool = False

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "prefName": self.pref_name,
            "cityName": self.city_name,
            "cityCode": self.city_code,
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "headline": self.headline,
            "released": self.released,
        }


@dataclass
class SedimentEvent(SedimentDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


@dataclass
class SedimentTelegram:
    """土砂電文の変換結果 (完全集合型のスコープつき)。"""

    pref_name: str
    drafts: list[SedimentDraft] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "prefName": self.pref_name,
            "drafts": [d.to_dict() for d in self.drafts],
        }


# ------------------------------------------
# 🌪️ 竜巻注意情報 (VPHW50 / VPHW51)
# ------------------------------------------
@dataclass
class TornadoDraft:
    kind: str = field(default="tornado")
    key: str = ""
    office: str = ""
    areas: list[str] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    # 🕐 有効期限 (Head/ValidDateTime)。無ければ None
    valid_until: str | None = None
    headline: str = ""
    text: str = ""
    # 👀 目撃情報付き (VPHW51) かどうか
    witnessed: bool = False

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "office": self.office,
            "areas": list(self.areas),
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "validUntil": self.valid_until,
            "headline": self.headline,
            "text": self.text,
            "witnessed": self.witnessed,
        }


@dataclass
class TornadoEvent(TornadoDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🌧️ 記録的短時間大雨情報 (VPOA50)
# ------------------------------------------
@dataclass
class RecordRainDraft:
    kind: str = field(default="record-rain")
    key: str = ""
    office: str = ""
    areas: list[str] = field(default_factory=list)
    # 📍 雨量を観測・解析した地点の原文。抽出できなければ None
    station: str | None = None
    # 🌧️ 雨量 (ミリ)。抽出できなければ None
    rainfall_mm: float | None = None
    # 🌧️ 雨量の原文 (例「約１００ミリ」)。抽出できなければ None
    rainfall_label: str | None = None
    # 🌧️ "observed" (観測) / "analysis" (解析雨量) / None
    rainfall_type: Literal["observed", "analysis"] | None = None
    report_datetime: str = ""
    time: str = ""
    headline: str = ""
    text: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "office": self.office,
            "areas": list(self.areas),
            "station": self.station,
            "rainfallMm": self.rainfall_mm,
            "rainfallLabel": self.rainfall_label,
            "rainfallType": self.rainfall_type,
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "headline": self.headline,
            "text": self.text,
        }


@dataclass
class RecordRainEvent(RecordRainDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🌧️ 顕著な大雨に関する情報 / 線状降水帯
# ------------------------------------------
@dataclass
class LinearRainDraft:
    kind: str = field(default="linear-rain")
    key: str = ""
    office: str = ""
    title: str = ""
    areas: list[str] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    headline: str = ""
    text: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "office": self.office,
            "title": self.title,
            "areas": list(self.areas),
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "headline": self.headline,
            "text": self.text,
        }


@dataclass
class LinearRainEvent(LinearRainDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🌋 火山系 (VFVO**)
# ------------------------------------------
@dataclass
class VolcanoPlumeInfo:
    """噴煙の構造化詳細 (推定噴煙流向報 VFVO60 の ColorPlume)。"""

    direction: str | None
    height_above_crater_m: float | None

    def to_dict(self) -> dict:
        return {
            "direction": self.direction,
            "heightAboveCraterM": self.height_above_crater_m,
        }


@dataclass
class VolcanoEruptionInfo:
    """噴火そのものの構造化詳細 (噴火時刻・火口名)。"""

    time: str | None
    crater_name: str | None

    def to_dict(self) -> dict:
        return {"time": self.time, "craterName": self.crater_name}


@dataclass
class VolcanoAshfallWindow:
    """降灰予報の時間帯ごとの降灰範囲。"""

    start_time: str
    end_time: str
    # 🗾 降灰範囲ポリゴン (頂点列。{"lat": …, "lon": …}、小数4桁)
    polygon: list[dict[str, float]] = field(default_factory=list)
    direction: str | None = None
    distance_km: float | None = None
    areas: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "startTime": self.start_time,
            "endTime": self.end_time,
            "polygon": [dict(p) for p in self.polygon],
            "direction": self.direction,
            "distanceKm": self.distance_km,
            "areas": list(self.areas),
        }


@dataclass
class VolcanoAshfallInfo:
    """降灰予報の構造化詳細 (時間帯別の範囲 + 小さな噴石の落下)。"""

    windows: list[VolcanoAshfallWindow] = field(default_factory=list)
    ejecta_distance_km: float | None = None
    ejecta_size_cm: float | None = None

    def to_dict(self) -> dict:
        return {
            "windows": [w.to_dict() for w in self.windows],
            "ejectaDistanceKm": self.ejecta_distance_km,
            "ejectaSizeCm": self.ejecta_size_cm,
        }


@dataclass
class VolcanoDraft:
    kind: str = field(default="volcano")
    key: str = ""
    volcano_name: str = ""
    volcano_code: str | None = None
    lat: float | None = None
    lon: float | None = None
    category: str = "その他"
    level: int | None = None
    level_name: str | None = None
    areas: list[str] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    title: str = ""
    headline: str = ""
    text: str = ""
    plume: VolcanoPlumeInfo | None = None
    eruption: VolcanoEruptionInfo | None = None
    ashfall: VolcanoAshfallInfo | None = None

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "volcanoName": self.volcano_name,
            "volcanoCode": self.volcano_code,
            "lat": self.lat,
            "lon": self.lon,
            "category": self.category,
            "level": self.level,
            "levelName": self.level_name,
            "areas": list(self.areas),
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "title": self.title,
            "headline": self.headline,
            "text": self.text,
            "plume": self.plume.to_dict() if self.plume is not None else None,
            "eruption": self.eruption.to_dict() if self.eruption is not None else None,
            "ashfall": self.ashfall.to_dict() if self.ashfall is not None else None,
        }


@dataclass
class VolcanoEvent(VolcanoDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🌏 地震関連の臨時・解説情報 (VYSE50〜52 / VYSE60)
# ------------------------------------------
@dataclass
class QuakeAdvisoryDraft:
    kind: str = field(default="quake-advisory")
    key: str = ""
    category: str = ""
    keyword: str | None = None
    office: str = ""
    title: str = ""
    headline: str = ""
    text: str = ""
    report_datetime: str = ""
    time: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "category": self.category,
            "keyword": self.keyword,
            "office": self.office,
            "title": self.title,
            "headline": self.headline,
            "text": self.text,
            "reportDatetime": self.report_datetime,
            "time": self.time,
        }


@dataclass
class QuakeAdvisoryEvent(QuakeAdvisoryDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🌦️ 気象情報 (顕著な大雨以外)
# ------------------------------------------
@dataclass
class WeatherInfoDraft:
    kind: str = field(default="weather-info")
    key: str = ""
    office: str = ""
    title: str = ""
    category: str = "その他"
    areas: list[str] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    headline: str = ""
    text: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "office": self.office,
            "title": self.title,
            "category": self.category,
            "areas": list(self.areas),
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "headline": self.headline,
            "text": self.text,
        }


@dataclass
class WeatherInfoEvent(WeatherInfoDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🚢 海上警報 (VPZU54 / VPZU53 / VPCU51)
# ------------------------------------------
# 📌 v0.2.0 で追加した4種別は当初 aegis-lib-core の EventKind
# 共用体に無く、Node 版では封筒を Omit<A2sEventBase, "kind">
# で差し替えていた。core v0.2.0 で共用体へ昇格し、Node 版は
# v0.2.1 で差し替えを解消済み。Python 版の Event クラスは
# 従来どおり Draft + _EnvelopeFields の形で揃える
@dataclass
class MarineWarningEntry:
    """海上警報の種別1件 (種別 × 対象海域)。"""

    # ⚠️ 警報種別名 (電文の原文)
    name: str
    # ⚠️ 警報種別コード (電文の原文)
    code: str
    # 📍 その種別の対象海域名 (文書順)
    areas: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "code": self.code,
            "areas": list(self.areas),
        }


@dataclass
class MarineWarningDraft:
    kind: str = field(default="marine-warning")
    key: str = ""
    # 📌 "general" (全般海上警報) / "local" (地方海上警報)
    category: str = ""
    # 🏢 編集官署 (実発表官署。欠落時は PublishingOffice)
    office: str = ""
    title: str = ""
    # 📍 対象海域の和集合 (文書順)
    areas: list[str] = field(default_factory=list)
    warnings: list[MarineWarningEntry] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    valid_until: str | None = None
    # 📢 生成見出し (Headline/Text は海上系では空)
    headline: str = ""
    text: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "category": self.category,
            "office": self.office,
            "title": self.title,
            "areas": list(self.areas),
            "warnings": [w.to_dict() for w in self.warnings],
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "validUntil": self.valid_until,
            "headline": self.headline,
            "text": self.text,
        }


@dataclass
class MarineWarningEvent(MarineWarningDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🚢 海上予報 (VPCY51)
# ------------------------------------------
@dataclass
class MarineForecastDraft:
    kind: str = field(default="marine-forecast")
    key: str = ""
    office: str = ""
    title: str = ""
    areas: list[str] = field(default_factory=list)
    # ⚠️ 予報時点で有効な海上警報 (Body/Warning 由来)
    warnings: list[MarineWarningEntry] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    target_date_time: str | None = None
    valid_until: str | None = None
    headline: str = ""
    text: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "office": self.office,
            "title": self.title,
            "areas": list(self.areas),
            "warnings": [w.to_dict() for w in self.warnings],
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "targetDateTime": self.target_date_time,
            "validUntil": self.valid_until,
            "headline": self.headline,
            "text": self.text,
        }


@dataclass
class MarineForecastEvent(MarineForecastDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🌤️ 天気予報 (VPFD51 / VPFG50 / VPFW50)
# ------------------------------------------
@dataclass
class ForecastDraft:
    kind: str = field(default="forecast")
    key: str = ""
    # 📌 "daily" (府県天気予報) / "overview" (天気概況) / "weekly" (週間予報)
    category: str = ""
    office: str = ""
    title: str = ""
    areas: list[str] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    target_date_time: str | None = None
    valid_until: str | None = None
    headline: str = ""
    text: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "category": self.category,
            "office": self.office,
            "title": self.title,
            "areas": list(self.areas),
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "targetDateTime": self.target_date_time,
            "validUntil": self.valid_until,
            "headline": self.headline,
            "text": self.text,
        }


@dataclass
class ForecastEvent(ForecastDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🔭 長期見通し (VPFD60 / VPFD61 / VPFW60 / VPAW51 / VPZK50 /
# VPCK50 / VPZK70 / VPCK70)
# ------------------------------------------
@dataclass
class OutlookDraft:
    kind: str = field(default="outlook")
    key: str = ""
    # 📌 "possibility" (早期注意情報) / "early-weather" (早期天候
    # 情報) / "seasonal" (季節予報) / "two-week" (2週間気温予報)
    category: str = ""
    office: str = ""
    title: str = ""
    areas: list[str] = field(default_factory=list)
    report_datetime: str = ""
    time: str = ""
    target_date_time: str | None = None
    valid_until: str | None = None
    headline: str = ""
    text: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "key": self.key,
            "category": self.category,
            "office": self.office,
            "title": self.title,
            "areas": list(self.areas),
            "reportDatetime": self.report_datetime,
            "time": self.time,
            "targetDateTime": self.target_date_time,
            "validUntil": self.valid_until,
            "headline": self.headline,
            "text": self.text,
        }


@dataclass
class OutlookEvent(OutlookDraft, _EnvelopeFields):
    def to_dict(self) -> dict:
        return _with_envelope(super().to_dict(), self)


# ------------------------------------------
# 🌍 遠地地震に関する情報 (気象庁防災情報XML VXSE53 のうち
# Head/Title が「遠地地震に関する情報」のもの)
# ------------------------------------------
# 📌 専用コードは無く、国内の震源・震度に関する情報と VXSE53 を
# 共用する。国内地震は P2P / DMDSS 経路が担うため、本経路では
# 遠地電文だけを quake の下書き (aegis_lib_foreign の QuakeDraft)
# へ変換する。同一視キーは他経路と同じ "551:<発生時刻>|@<緯度
# 1桁>,<経度1桁>" (判断記録 3.13)


# 📦 本経路がイベント型ドメインとして出す下書きの判別共用体
# (Node 版 JmaXmlDraft 相当)。完全集合型の sediment / warning は
# poll 結果の別フィールドで返るため含まない
JmaXmlDraft = (
    QuakeDraft
    | FloodDraft
    | TornadoDraft
    | RecordRainDraft
    | LinearRainDraft
    | VolcanoDraft
    | QuakeAdvisoryDraft
    | WeatherInfoDraft
    | MarineWarningDraft
    | MarineForecastDraft
    | ForecastDraft
    | OutlookDraft
)
