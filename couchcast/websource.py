"""Search a website you add yourself, from its search-results page.

The address you give contains {query} where the search words go. CouchCast
loads that page and collects magnet links: straight from the list if they're
there, otherwise from the result pages it links to. Names come from the
magnet link (or the link text), sizes from the magnet link or the page,
and seeders from the page when it shows them. Anything it can't find is
left unknown, and the recommendations say so."""

from __future__ import annotations

import asyncio
import html
import re
from urllib.parse import parse_qs, quote, unquote_plus, urljoin, urlparse

import httpx

# Some sites turn away requests that don't look like a browser.
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en"}
MAGNET = re.compile(r"magnet:\?[^\"'<>\s]+", re.I)
ANCHOR = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(TiB|GiB|MiB|KiB|TB|GB|MB|KB)\b", re.I)
SEEDS = re.compile(r"seed(?:er)?s?\b[^0-9<]{0,40}(?:<[^>]+>\s*)*([\d,]+)", re.I)
TAGS = re.compile(r"<[^>]+>")
CELL = re.compile(r"<t([dh])\b[^>]*>(.*?)</t[dh]>", re.I | re.S)
UNITS = {"t": 1024 ** 4, "g": 1024 ** 3, "m": 1024 ** 2, "k": 1024}
MAX_DETAIL_PAGES = 12


class WebSourceError(RuntimeError):
    pass


def search_url(template: str, query: str) -> str:
    if "{query}" not in template:
        raise WebSourceError("the address needs {query} where the search words go")
    return template.replace("{query}", quote(query))


def _size(text: str) -> int:
    m = SIZE.search(text)
    if not m:
        return 0
    return int(float(m.group(1).replace(",", ".")) * UNITS[m.group(2)[0].lower()])


def _seeds(text: str) -> int | None:
    m = SEEDS.search(text)
    return int(m.group(1).replace(",", "")) if m else None


def _from_magnet(link: str) -> dict:
    q = parse_qs(urlparse(link).query)
    return {"name": unquote_plus(q.get("dn", [""])[0]).strip(),
            "size": int(q.get("xl", ["0"])[0] or 0) if q.get("xl", ["0"])[0].isdigit() else 0}


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAGS.sub(" ", fragment))).strip()


def _columns(page: str, row_start: int) -> dict[str, int]:
    """Which column holds size / seeders, from the table's header row."""
    head_end = page.rfind("</th>", 0, row_start)
    if head_end < 0:
        return {}
    head_start = page.rfind("<tr", 0, head_end)
    cells = [_text(c[1]).lower() for c in CELL.findall(page[head_start:head_end + 5])]
    cols = {}
    for i, c in enumerate(cells):
        if "seed" in c or c in ("se", "s"):
            cols.setdefault("seeders", i)
        elif "size" in c:
            cols.setdefault("size", i)
    return cols


def magnets_in(page: str, fallback_name: str = "") -> list[dict]:
    """Magnet links on a page, with whatever we can tell about each."""
    out, seen = [], set()
    for m in MAGNET.finditer(page):
        link = html.unescape(m.group(0))
        btih = re.search(r"btih:([0-9a-z]+)", link, re.I)
        key = (btih.group(1).lower() if btih else link)
        if key in seen:
            continue
        seen.add(key)
        info = _from_magnet(link)
        # Size and seeders are usually in the same table row: look nearby.
        start = page.rfind("<tr", 0, m.start())
        end = page.find("</tr>", m.end())
        row = page[start:end] if 0 <= start and end > 0 and end - start < 6000 else \
            page[max(0, m.start() - 1500): m.end() + 1500]
        row_text = _text(row)
        size, seeds = _size(row_text), _seeds(row)
        if 0 <= start and end > 0:
            cols, cells = _columns(page, start), [_text(c[1]) for c in CELL.findall(row)]
            if "seeders" in cols and cols["seeders"] < len(cells):
                digits = re.sub(r"[^\d]", "", cells[cols["seeders"]])
                seeds = int(digits) if digits else seeds
            if "size" in cols and cols["size"] < len(cells):
                size = _size(cells[cols["size"]]) or size
        name = info["name"] or fallback_name
        if not name:
            anchors = [_text(a[1]) for a in ANCHOR.findall(row) if len(_text(a[1])) > 8]
            name = max(anchors, key=len) if anchors else ""
        if not name:
            continue
        out.append({"name": name, "link": link, "size": info["size"] or size, "seeders": seeds, "peers": 0})
    return out


def result_links(page: str, base: str, query: str) -> list[tuple[str, str]]:
    """Links on a results page that look like results for this search."""
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1]
    host = urlparse(base).hostname
    out, seen = [], set()
    for href, inner in ANCHOR.findall(page):
        text = _text(inner)
        url = urljoin(base, html.unescape(href))
        if urlparse(url).hostname != host or url in seen or url.rstrip("/") == base.rstrip("/"):
            continue
        hay = (text + " " + unquote_plus(urlparse(url).path)).lower().replace(".", " ").replace("-", " ")
        if words and sum(w in hay for w in words) >= max(1, (len(words) + 1) // 2) and len(text) > 3:
            seen.add(url)
            out.append((url, text))
    return out[:MAX_DETAIL_PAGES]


async def _get(client: httpx.AsyncClient, url: str) -> str:
    r = await client.get(url, headers=HEADERS, timeout=20)
    if r.status_code in (403, 503) and "cloudflare" in r.text.lower():
        raise WebSourceError("the site is blocking automated requests (Cloudflare check)")
    r.raise_for_status()
    return r.text


async def search(client: httpx.AsyncClient, template: str, query: str) -> list[dict]:
    url = search_url(template, query)
    try:
        page = await _get(client, url)
    except httpx.HTTPStatusError as e:
        raise WebSourceError(f"the search page answered HTTP {e.response.status_code}") from None
    except httpx.HTTPError as e:
        raise WebSourceError(f"couldn't load the search page ({e.__class__.__name__})") from None
    found = magnets_in(page)
    if len(found) >= 2:
        return found
    # No magnets on the list itself: open the results.
    links = result_links(page, url, query)
    sem = asyncio.Semaphore(6)

    async def detail(link: str, text: str) -> list[dict]:
        async with sem:
            try:
                sub = await _get(client, link)
            except (httpx.HTTPError, WebSourceError):
                return []
        got = magnets_in(sub, fallback_name=text)[:2]
        page_size, page_seeds = _size(_text(sub)), _seeds(sub)
        for g in got:
            g["size"] = g["size"] or page_size
            g["seeders"] = g["seeders"] if g["seeders"] is not None else page_seeds
        return got

    for batch in await asyncio.gather(*(detail(u, t) for u, t in links)):
        found.extend(batch)
    return found


async def test(template: str) -> dict:
    """Check a site's search address works. Uses a common word as the search."""
    async with httpx.AsyncClient(follow_redirects=True) as c:
        try:
            page = await _get(c, search_url(template, "the"))
        except httpx.HTTPStatusError as e:
            raise WebSourceError(f"the search page answered HTTP {e.response.status_code}") from None
        except httpx.HTTPError as e:
            raise WebSourceError(f"couldn't load the search page ({e.__class__.__name__})") from None
    n = len(magnets_in(page)) or len(result_links(page, search_url(template, "the"), "the"))
    return {"ok": True, "results": n}
