"""Offline transformation helpers copied from the original collector."""
from datetime import date, datetime, timedelta, timezone
import re
import urllib.parse

KST = timezone(timedelta(hours=9))
APIS = {
    "general_restaurants": ("일반음식점", 2400),
    "rest_cafes": ("휴게음식점", 800),
}
# 새 API는 지역 코드가 필수입니다. 시도별 "_ALL" 코드 16개를 합치면 전국입니다.
# (행정안전부 공지 NOTICE_0000000005228, 붙임2 2026-07-02판)
REGIONS = tuple("6110000 6260000 6270000 6280000 6300000 6310000 5690000 6410000 6530000 6430000 6440000 6540000 6130000 6470000 6480000 6500000".split())
SIDOS = set("서울특별시 부산광역시 대구광역시 인천광역시 광주광역시 대전광역시 울산광역시 세종특별자치시 경기도 강원특별자치도 강원도 충청북도 충청남도 전북특별자치도 전라북도 전라남도 전남광주통합특별시 경상북도 경상남도 제주특별자치도".split())


class FetchError(Exception):
    """키나 외부 응답을 포함하지 않는 한국어 오류만 사용합니다."""


class Secrets:
    def __init__(self, raw=""):
        decoded = urllib.parse.unquote(raw.strip())
        self.key = decoded
        forms = {raw.strip(), decoded}
        for value in tuple(forms):
            forms.update((urllib.parse.quote(value, safe=""),
                          urllib.parse.quote_plus(value, safe="")))
        self.forms = sorted((v for v in forms if v), key=len, reverse=True)

    def hide(self, text):
        for value in self.forms:
            # 퍼센트 인코딩의 대소문자 차이까지 숨깁니다.
            text = re.sub(re.escape(value), lambda _: "[키 숨김]", text,
                          flags=re.IGNORECASE)
        return text

    def clean(self, value):
        if isinstance(value, str):
            return self.hide(value)
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        if isinstance(value, dict):
            return {self.hide(str(k)): self.clean(v) for k, v in value.items()}
        return value


def text_field(item, key):
    value = item.get(key)
    return "" if value is None else str(value).strip()


def parse_date(value):
    value = str(value or "").strip()
    try:
        if re.fullmatch(r"\d{8}", value):
            return datetime.strptime(value, "%Y%m%d").date()
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def update_stamp(item):
    value = text_field(item, "DAT_UPDT_PNT")
    digits = re.sub(r"\D", "", value)
    try:
        return datetime.strptime(digits, "%Y%m%d%H%M%S").isoformat(sep=" ")
    except ValueError:
        return ""


def address_prefix(address):
    tokens = address.split()
    if not tokens or tokens[0] not in SIDOS:
        return None
    sido = tokens.pop(0)
    if sido == "세종특별자치시":
        return sido, "", tokens
    if not tokens or not re.fullmatch(r"[가-힣]+[시군구]", tokens[0]):
        return None
    districts = [tokens.pop(0)]
    if districts[0].endswith("시") and tokens and re.fullmatch(r"[가-힣]+구", tokens[0]):
        districts.append(tokens.pop(0))
    return sido, " ".join(districts), tokens


def is_dong(token):
    return bool(re.fullmatch(r"[가-힣0-9·]+(?:동|읍|면|\d+가)", token))


def split_area(lot, road):
    prefix = address_prefix(lot)
    if prefix and prefix[2] and is_dong(prefix[2][0]):
        return prefix[0], prefix[1], prefix[2][0]
    # 지번 주소를 나눌 수 없으면 도로명 주소의 시도/시군구와 괄호를 사용합니다.
    prefix = address_prefix(road) or prefix
    if prefix:
        for bracket in re.findall(r"\(([^()]*)\)", road):
            for token in re.split(r"[,\s]+", bracket):
                if is_dong(token):
                    return prefix[0], prefix[1], token
    return None


def classify(api, detail):
    compact = re.sub(r"\s+", "", detail)
    cafe = any(word in compact for word in ("커피숍", "다방", "찻집", "카페", "까페"))
    if cafe and "키즈카페" not in compact and "키즈까페" not in compact:
        return "카페"
    return "식당" if api == "general_restaurants" else "기타"


def temporary(item):
    wording = " ".join(text_field(item, k) for k in ("BPLC_NM", "LOTNO_ADDR", "ROAD_NM_ADDR"))
    if any(word in wording for word in ("행사장", "축제", "박람회", "한시적")):
        return True
    licensed = parse_date(item.get("LCPMT_YMD"))
    closed = parse_date(item.get("CLSBIZ_YMD"))
    return bool(licensed and closed and 0 <= (closed - licensed).days <= 31)


def merge_records(records):
    merged = {}
    for api, item in records:
        number = text_field(item, "MNG_NO")
        if not number:
            raise FetchError("고유번호가 없는 응답이 있어 안전하게 중단했습니다.")
        key = (api, number)
        old = merged.get(key)
        if old is None:
            merged[key] = dict(item)
            continue
        rank = lambda row: (update_stamp(row), text_field(row, "SALS_STTS_CD") == "03",
                            text_field(row, "CLSBIZ_YMD"))
        newer, older = (item, old) if rank(item) >= rank(old) else (old, item)
        merged[key] = {**older, **newer}
    return merged


def transform(records, start, today):
    latest = max((update_stamp(item) for _, item in records), default="")
    areas, shops = {}, []
    excluded = {"temporary": 0, "address": 0}
    for (api, number), item in sorted(merge_records(records).items()):
        if temporary(item):
            excluded["temporary"] += 1
            continue
        licensed = parse_date(item.get("LCPMT_YMD"))
        closed = parse_date(item.get("CLSBIZ_YMD"))
        if not any(d and start <= d <= today for d in (licensed, closed)):
            continue
        area = split_area(text_field(item, "LOTNO_ADDR"), text_field(item, "ROAD_NM_ADDR"))
        if not area:
            excluded["address"] += 1
            continue
        area_id = "|".join(area)
        areas[area_id] = dict(zip(("sido", "sigungu", "dong"), area), id=area_id)
        detail = text_field(item, "BZSTAT_SE_NM")
        shops.append({"id": api + ":" + number, "areaId": area_id,
                      "name": text_field(item, "BPLC_NM"), "type": classify(api, detail),
                      "detail": detail,
                      "address": text_field(item, "ROAD_NM_ADDR") or text_field(item, "LOTNO_ADDR"),
                      "licensed": licensed.isoformat() if licensed else "",
                      "closed": closed.isoformat() if closed else ""})
    return {"sample": False, "updated": latest[:10],
            "areas": sorted(areas.values(), key=lambda a: (a["sido"], a["sigungu"], a["dong"])),
            "shops": shops}, excluded

