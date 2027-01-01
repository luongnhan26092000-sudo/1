#!/usr/bin/env python3
"""Refresh the Bảng giá dầu data.json from Petrolimex public price data.

Primary source: Petrolimex's public CMS endpoint.
Fallback: VietFuel API's Petrolimex-only endpoint.
The updater appends a new history period only when one of the four app products
changes, and always advances dataThrough after a complete successful read.
"""

from __future__ import annotations

import base64
import html
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data.json"
VN_TZ = timezone(timedelta(hours=7))
REQUIRED = ("do", "do001", "e10", "e5")

PETROLIMEX_CMS_BASE = "https://portals.petrolimex.com.vn/~apis/portals/cms.item/search"
VIETFUEL_URL = "https://vietfuel-api.tranqui.workers.dev/api/v1/fuel-prices/petrolimex"
NEWS_LIST_URL = "https://www.petrolimex.com.vn/ndi/thong-cao-bao-chi.html"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; BangGiaDauPriceBot/1.0; +https://github.com/luongnhan26092000-sudo/1)",
    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
    "Cache-Control": "no-cache",
}


def http_get(url: str, accept: str = "application/json") -> bytes:
    headers = dict(HEADERS)
    headers["Accept"] = accept
    request = Request(url, headers=headers)
    with urlopen(request, timeout=25) as response:
        if response.status < 200 or response.status >= 300:
            raise RuntimeError(f"HTTP {response.status}: {url}")
        return response.read()


def fetch_json(url: str) -> dict[str, Any]:
    raw = http_get(url, "application/json")
    parsed = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(parsed, dict):
        raise ValueError("API không trả JSON object")
    return parsed


def petrolimex_cms_url() -> str:
    query = {
        "FilterBy": {
            "And": [
                {"SystemID": {"Equals": "6783dc1271ff449e95b74a9520964169"}},
                {"RepositoryID": {"Equals": "a95451e23b474fe5886bfb7cf843f53c"}},
                {"RepositoryEntityID": {"Equals": "3801378fe1e045b1afa10de7c5776124"}},
                {"Status": {"Equals": "Published"}},
            ]
        },
        "SortBy": {"LastModified": "Descending"},
        "Pagination": {
            "TotalRecords": -1,
            "TotalPages": 0,
            "PageSize": 0,
            "PageNumber": 0,
        },
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(query, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    return PETROLIMEX_CMS_BASE + "?" + urlencode({"x-request": encoded})


def as_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Accept the main API envelopes and the Petrolimex CMS Objects envelope."""
    for key in ("Objects", "objects", "data", "Data", "items", "Items", "results", "Results"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = as_list(value)
            if nested:
                return nested
    return []


def norm_text(value: Any) -> str:
    text = unicodedata.normalize("NFD", str(value or ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", text).strip().lower()


def parse_price(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        amount = int(round(value))
        return amount if amount > 0 else None
    digits = re.sub(r"[^0-9]", "", str(value))
    if not digits:
        return None
    amount = int(digits)
    return amount if amount > 0 else None


def pick_number(item: dict[str, Any], names: tuple[str, ...]) -> int | None:
    lowered = {str(k).lower(): v for k, v in item.items()}
    for name in names:
        if name.lower() in lowered:
            value = parse_price(lowered[name.lower()])
            if value:
                return value
    return None


def product_key(name: str) -> str | None:
    n = norm_text(name)
    compact = n.replace(" ", "")
    # Diesel first, because these names also contain decimal grade notation.
    if "0,001" in n or "0.001" in n or "0001s" in compact:
        return "do001"
    if "0,05" in n or "0.05" in n or "005s" in compact:
        return "do"
    if "e5" in compact and "92" in n:
        return "e5"
    # The app currently tracks E10 RON 95 grade III (Mức 3), not grade V.
    if "95" in n and ("iii" in n or "muc 3" in n or "muc3" in compact):
        return "e10"
    return None


def choose_source_item(item: dict[str, Any]) -> dict[str, Any] | None:
    sources = item.get("sources")
    if isinstance(sources, list):
        for source in sources:
            if not isinstance(source, dict):
                continue
            source_name = norm_text(source.get("source") or source.get("brand") or source.get("provider"))
            if "petrolimex" in source_name:
                return {**item, **source}
        return None
    return item


def extract_prices(payload: dict[str, Any]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    objects = as_list(payload)
    for raw_item in objects:
        item = choose_source_item(raw_item)
        if not item:
            continue
        name = str(
            item.get("Title") or item.get("title") or item.get("name")
            or item.get("EnglishTitle") or item.get("productName") or item.get("fuel_name") or ""
        )
        key = product_key(name)
        if not key:
            continue
        zone1 = pick_number(item, ("Zone1Price", "region1", "zone1", "zone_1", "region1_price", "price1"))
        zone2 = pick_number(item, ("Zone2Price", "region2", "zone2", "zone_2", "region2_price", "price2"))
        # Flat-price sources may only expose `price`; for Petrolimex both zones are expected.
        if zone1 is None:
            zone1 = pick_number(item, ("price", "Price"))
        if zone2 is None:
            zone2 = pick_number(item, ("price", "Price"))
        if zone1 and zone2:
            result[key] = {"v1": zone1, "v2": zone2}
    missing = [key for key in REQUIRED if key not in result]
    if missing:
        raise ValueError("Nguồn giá thiếu sản phẩm: " + ", ".join(missing))
    return result


def fetch_petrolimex_prices() -> tuple[dict[str, dict[str, int]], dict[str, Any]]:
    errors: list[str] = []

    # Primary: Petrolimex's own public CMS data endpoint.
    try:
        payload = fetch_json(petrolimex_cms_url())
        prices = extract_prices(payload)
        return prices, payload
    except Exception as exc:  # try independent fallback if the CMS endpoint changes
        errors.append(f"Petrolimex CMS: {exc}")

    # Fallback: public aggregator's Petrolimex-only response; all values are still
    # matched to the Petrolimex source, not another distributor.
    try:
        payload = fetch_json(VIETFUEL_URL + "?t=" + str(int(datetime.now().timestamp())))
        prices = extract_prices(payload)
        return prices, payload
    except Exception as exc:
        errors.append(f"VietFuel fallback: {exc}")

    raise RuntimeError("Không lấy được đủ 4 mặt hàng giá Petrolimex. " + " | ".join(errors))


def strip_html(text: str) -> str:
    text = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", " ", text, flags=re.I)
    text = re.sub(r"<style\b[^>]*>[\s\S]*?</style>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(re.sub(r"\s+", " ", text))


def parse_effective_from_text(text: str) -> datetime | None:
    # Example: "từ 00 giờ 00 phút ngày 01 tháng 01 năm 2027".
    patterns = [
        r"(?:từ\s*(?:thời điểm\s*)?)?(\d{1,2})\s*giờ\s*(\d{1,2})\s*phút\s*ngày\s*(\d{1,2})\s*tháng\s*(\d{1,2})\s*năm\s*(\d{4})",
        r"(?:từ\s*(?:thời điểm\s*)?)?(\d{1,2})\s*giờ\s*(\d{1,2})\s*phút\s*ngày\s*(\d{1,2})[./](\d{1,2})[./](\d{4})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if match:
            hour, minute, day, month, year = map(int, match.groups())
            try:
                return datetime(year, month, day, hour, minute, tzinfo=VN_TZ)
            except ValueError:
                continue
    return None


def official_effective_time() -> datetime | None:
    """Read the newest Petrolimex price-adjustment announcement for exact effective time."""
    listing = http_get(NEWS_LIST_URL, "text/html,application/xhtml+xml")
    page = listing.decode("utf-8", errors="replace")
    links = re.findall(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>([\s\S]*?)</a>", page, flags=re.I)
    candidates: list[str] = []
    for href, label in links:
        label_text = norm_text(strip_html(label))
        href_text = norm_text(href)
        if "dieu chinh gia xang dau" in label_text or "dieu-chinh-gia-xang-dau" in href_text:
            candidates.append(urljoin(NEWS_LIST_URL, html.unescape(href)))
    # Latest press release normally appears first on the Petrolimex news list.
    for url in candidates[:6]:
        try:
            article = http_get(url, "text/html,application/xhtml+xml").decode("utf-8", errors="replace")
            effective = parse_effective_from_text(strip_html(article))
            if effective:
                return effective
        except Exception:
            continue
    return None


def metadata_effective_time(payload: dict[str, Any]) -> datetime | None:
    keys = ("effectiveAt", "effective_at", "priceDateTime", "price_date_time", "updatedAt", "updated_at", "LastModified")
    containers = [payload]
    if isinstance(payload.get("meta"), dict):
        containers.insert(0, payload["meta"])
    for container in containers:
        for key in keys:
            value = container.get(key)
            if not value:
                continue
            text = str(value).strip().replace("Z", "+00:00")
            try:
                dt = datetime.fromisoformat(text)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=VN_TZ)
                return dt.astimezone(VN_TZ)
            except ValueError:
                pass
    return None


def load_data() -> dict[str, Any]:
    if not DATA_FILE.exists():
        return {"dataThrough": datetime.now(VN_TZ).date().isoformat(), "periods": []}
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("periods"), list):
        raise ValueError("data.json hiện tại không đúng cấu trúc periods[]")
    return data


def period_values(period: dict[str, Any]) -> dict[str, dict[str, int | None]]:
    output: dict[str, dict[str, int | None]] = {"v1": {}, "v2": {}}
    for zone in ("v1", "v2"):
        vals = period.get(zone) if isinstance(period.get(zone), dict) else {}
        for key in REQUIRED:
            output[zone][key] = parse_price(vals.get(key))
    return output


def main() -> int:
    data = load_data()
    prices, payload = fetch_petrolimex_prices()
    now = datetime.now(VN_TZ)
    effective = official_effective_time() or metadata_effective_time(payload)
    if effective is None:
        # Conservative fallback. The regular automation checks every 15 minutes;
        # the official announcement parser above is preferred for exact time.
        minute = (now.minute // 15) * 15
        effective = now.replace(minute=minute, second=0, microsecond=0)

    periods = data["periods"]
    periods.sort(key=lambda p: str(p.get("from", "")))
    latest = periods[-1] if periods else None
    latest_values = period_values(latest) if latest else {"v1": {}, "v2": {}}

    changed = False
    for zone in ("v1", "v2"):
        for key in REQUIRED:
            old = latest_values.get(zone, {}).get(key)
            new = prices[key][zone]
            if old is not None and old != new:
                changed = True
            elif old is None:
                # Missing E10/E5 in an older diesel-only JSON counts as a data change
                # so the new period records all four supported products together.
                changed = True

    if changed:
        if latest:
            try:
                latest_time = datetime.fromisoformat(str(latest["from"]).replace("Z", "+00:00"))
                if latest_time.tzinfo is None:
                    latest_time = latest_time.replace(tzinfo=VN_TZ)
                if effective <= latest_time.astimezone(VN_TZ):
                    effective = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
            except Exception:
                pass
        period = {
            "from": effective.strftime("%Y-%m-%dT%H:%M"),
            "v1": {key: prices[key]["v1"] for key in REQUIRED},
            "v2": {key: prices[key]["v2"] for key in REQUIRED},
        }
        periods.append(period)
        periods.sort(key=lambda p: str(p.get("from", "")))
        print(f"Giá Petrolimex thay đổi; đã thêm kỳ hiệu lực {period['from']}.")
    else:
        print("Giá Petrolimex chưa thay đổi; không tạo kỳ lịch sử trùng.")

    data["periods"] = periods
    data["dataThrough"] = max(str(data.get("dataThrough", "0000-00-00")), now.date().isoformat())
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("dataThrough:", data["dataThrough"])
    print("Vùng 1:", {key: prices[key]["v1"] for key in REQUIRED})
    print("Vùng 2:", {key: prices[key]["v2"] for key in REQUIRED})
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        raise SystemExit(1)
