import asyncio
import json
import logging
import random
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse, urlencode, parse_qs, urlunparse

from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession

logger = logging.getLogger(__name__)

# Persistent session — keeps cookies between requests
_session: Optional[AsyncSession] = None
_session_warmed_up = False
_session_lock = asyncio.Lock()

BASE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "Cache-Control": "max-age=0",
    "Sec-Ch-Ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
}


@dataclass
class Ad:
    id: str
    title: str
    price: str
    url: str
    location: str
    image_url: Optional[str] = None
    description: Optional[str] = None


async def _get_session() -> AsyncSession:
    global _session, _session_warmed_up

    async with _session_lock:
        if _session is None:
            _session = AsyncSession(impersonate="chrome131")

        if not _session_warmed_up:
            try:
                logger.info("Warming up Avito session...")
                await _session.get(
                    "https://www.avito.ru/",
                    headers={**BASE_HEADERS, "Sec-Fetch-Site": "none"},
                    timeout=30,
                )
                await asyncio.sleep(random.uniform(2.0, 4.0))
                _session_warmed_up = True
                logger.info("Session warmed up, cookies acquired")
            except Exception as e:
                logger.warning("Warmup failed: %s", e)

    return _session


async def close_session() -> None:
    global _session, _session_warmed_up
    if _session is not None:
        await _session.close()
        _session = None
        _session_warmed_up = False


def _normalize_url(url: str) -> str:
    parsed = urlparse(url)
    params = parse_qs(parsed.query, keep_blank_values=True)
    params.pop("p", None)
    new_query = urlencode({k: v[0] for k, v in params.items()})
    return urlunparse(parsed._replace(query=new_query))


def _extract_from_next_data(html: str) -> list[Ad]:
    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    if not match:
        return []
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []

    ads: list[Ad] = []
    try:
        items = data["props"]["initialState"]["catalog"]["items"]
    except (KeyError, TypeError):
        items = []

    for item in items:
        try:
            ad_id = str(item.get("id", ""))
            if not ad_id:
                continue

            title = item.get("title", "")

            price_data = item.get("priceDetailed") or item.get("price") or {}
            if isinstance(price_data, dict):
                price = (
                    price_data.get("string")
                    or price_data.get("stringWithoutAccess")
                    or price_data.get("value")
                    or "Цена не указана"
                )
                if isinstance(price, (int, float)):
                    price = f"{int(price):,} ₽".replace(",", " ")
            else:
                price = str(price_data) if price_data else "Цена не указана"

            slug = item.get("urlPath") or item.get("url") or ""
            ad_url = f"https://www.avito.ru{slug}" if slug.startswith("/") else slug

            location_data = item.get("location") or {}
            if isinstance(location_data, dict):
                location = location_data.get("name") or ""
            else:
                location = str(location_data)

            images = item.get("images") or item.get("gallery") or []
            image_url = None
            if images and isinstance(images, list):
                first = images[0]
                if isinstance(first, dict):
                    image_url = (
                        first.get("864x864")
                        or first.get("640x480")
                        or first.get("url")
                        or next(iter(first.values()), None)
                    )
                else:
                    image_url = str(first)

            description = item.get("description", "")
            if description and len(description) > 200:
                description = description[:200] + "…"

            ads.append(
                Ad(
                    id=ad_id,
                    title=title,
                    price=price,
                    url=ad_url,
                    location=location,
                    image_url=image_url,
                    description=description,
                )
            )
        except Exception as e:
            logger.debug("Error parsing item: %s", e)
            continue

    return ads


def _extract_from_html(html: str) -> list[Ad]:
    soup = BeautifulSoup(html, "html.parser")
    ads: list[Ad] = []

    for item in soup.select('[data-marker="item"]'):
        try:
            ad_id = item.get("data-item-id") or item.get("id", "")
            if not ad_id:
                continue

            title_el = item.select_one('[itemprop="name"], [data-marker="item-title"]')
            title = title_el.get_text(strip=True) if title_el else ""

            price_el = item.select_one(
                '[data-marker="item-price"] meta[itemprop="price"], [class*="price"]'
            )
            if price_el:
                price = price_el.get("content") or price_el.get_text(strip=True)
            else:
                price = "Цена не указана"

            link_el = (
                item.select_one('a[data-marker="item-title"]') or item.select_one("a[href]")
            )
            href = link_el.get("href", "") if link_el else ""
            ad_url = f"https://www.avito.ru{href}" if href.startswith("/") else href

            loc_el = item.select_one('[data-marker="item-location"]')
            location = loc_el.get_text(strip=True) if loc_el else ""

            img_el = item.select_one("img[src]")
            image_url = img_el.get("src") if img_el else None

            ads.append(
                Ad(
                    id=str(ad_id),
                    title=title,
                    price=str(price),
                    url=ad_url,
                    location=location,
                    image_url=image_url,
                )
            )
        except Exception as e:
            logger.debug("HTML fallback parse error: %s", e)
            continue

    return ads


async def fetch_ads(url: str) -> tuple[list[Ad], bool]:
    """
    Returns (ads, should_retry_later).
    should_retry_later=True means 429 — caller should back off significantly.
    """
    clean_url = _normalize_url(url)
    session = await _get_session()

    # Build referer from the search URL origin
    parsed = urlparse(clean_url)
    referer = f"{parsed.scheme}://{parsed.netloc}/"

    headers = {
        **BASE_HEADERS,
        "Referer": referer,
        "Sec-Fetch-Site": "same-origin",
    }

    try:
        resp = await session.get(
            clean_url,
            headers=headers,
            timeout=30,
            allow_redirects=True,
        )
    except Exception as e:
        logger.error("fetch_ads request error for %s: %s", clean_url, e)
        return [], False

    if resp.status_code == 429:
        logger.warning("Avito rate-limited (429) for %s — will back off", clean_url)
        return [], True

    if resp.status_code == 403:
        logger.warning("Avito blocked (403) for %s — resetting session", clean_url)
        global _session_warmed_up
        _session_warmed_up = False
        return [], True

    if resp.status_code != 200:
        logger.warning("Avito returned %s for %s", resp.status_code, clean_url)
        return [], False

    html = resp.text
    ads = _extract_from_next_data(html)
    if not ads:
        logger.debug("__NEXT_DATA__ extraction failed, trying HTML fallback")
        ads = _extract_from_html(html)

    return ads, False


async def fetch_ads_with_retry(url: str) -> list[Ad]:
    """
    Fetch with smart retry:
    - On 429/403: wait 60-90 seconds and try once more (re-warms session)
    - On empty result: try once more after short delay
    """
    ads, rate_limited = await fetch_ads(url)

    if rate_limited:
        wait = random.uniform(60, 90)
        logger.info("Backing off %.0f seconds due to rate limit...", wait)
        await asyncio.sleep(wait)
        # Force re-warmup
        global _session_warmed_up
        _session_warmed_up = False
        ads, _ = await fetch_ads(url)
        return ads

    if not ads:
        await asyncio.sleep(random.uniform(10, 15))
        ads, _ = await fetch_ads(url)

    return ads
