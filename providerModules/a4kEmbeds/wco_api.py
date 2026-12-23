# -*- coding: utf-8 -*-
"""WatchNixtoons2 / WCOStream scraper (ported from Otaku + WNT2 addon)."""

from __future__ import annotations

import html
import json
import os
import re
import time
import urllib.parse
from functools import partial

import requests
import xbmcvfs

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

from providerModules.a4kEmbeds import wco_http
from providerModules.a4kEmbeds.core import tools

BASE_URL = "https://www.wcostream.tv/"
WCO_UA = wco_http.WCO_HTTP_UA
_series_episodes_cache = {}
_SHOW_LIST_MAX_AGE = 24 * 60 * 60
_MAX_SEARCHES = 5  # each costs ~1.5s (host throttle)


def _default_headers():
    return {
        "User-Agent": WCO_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
        "Cache-Control": "no-cache",
    }


def _request(method, url, data=None, headers=None, use_cache=True):
    request_headers = dict(headers or {})

    status = 0
    text = ""
    try:
        response = wco_http.request(
            method,
            url,
            data=data,
            headers=request_headers,
            timeout=20,
        )
    except requests.RequestException as exc:
        tools.log(f"wco: {url} failed ({exc})", "info")
        return None

    if response is not None:
        status = getattr(response, "status_code", 0) or 0
        if status < 400:
            text = getattr(response, "text", "") or ""
        else:
            tools.log(f"wco: HTTP {status} for {url}", "info")

    return text or None


def _clean_title(title):
    if not title:
        return ""
    cleaned = re.sub(r"\s*\([^)]*\)", "", title)
    cleaned = re.sub(r"\s*\[[^\]]*\]", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _truncate_search_title(title, max_length=40):
    if len(urllib.parse.quote_plus(title)) <= max_length:
        return title
    words = title.split()
    while len(words) > 1:
        words = words[1:]
        test_title = " ".join(words)
        if len(urllib.parse.quote_plus(test_title)) <= max_length:
            return test_title
    if words:
        return words[0][:max_length]
    return title[:max_length]


def _show_list(name):
    """Every show on one of the site's list pages, kept on disk for a day (WatchNixtoons2 addon's method)."""
    path = xbmcvfs.translatePath(f"special://temp/a4kEmbeds_wco_{name}.json")
    try:
        if time.time() - os.path.getmtime(path) < _SHOW_LIST_MAX_AGE:
            with open(path, encoding="utf-8") as cached:
                return json.load(cached)
    except (OSError, ValueError):
        pass

    shows = _parse_show_list(_request("GET", BASE_URL + name) or "")
    if shows:
        try:
            with open(path, "w", encoding="utf-8") as cached:
                json.dump(shows, cached)
        except OSError as exc:
            tools.log(f"wco: could not save {name} ({exc})", "info")
    return shows


def _parse_show_list(page):
    start = page.find('"anime-search"')
    end = page.find('"bartitle"', start)
    if start == -1 or end == -1:
        return []
    rows = re.findall(r'<li(?:\sdata-id="\d+")?>\s*<a href="([^"]+)"[^>]*>([^<]+)', page[start:end])
    # Without "?season=all&lang=sub" the show page holds the subbed and dubbed episodes together.
    return [{"title": name.strip(), "url": urllib.parse.urljoin(BASE_URL, link.split("?")[0])} for link, name in rows]


def search_series(title):
    search_title = _truncate_search_title((title or "").strip())
    if not search_title:
        return []

    data = {"catara": search_title, "konuara": "series"}
    response = _request(
        "POST",
        f"{BASE_URL}search",
        data=data,
        headers={"Referer": BASE_URL},
    )
    if not response:
        return []

    results = []
    if "aramamotoru" in response:
        start_pos = response.find("aramamotoru")
        end_pos = response.find("cizgiyazisi", start_pos)
        if start_pos != -1 and end_pos != -1:
            section = response[start_pos:end_pos]
            pattern = r'<a href="(?P<link>[^"]+)[^>]*>(?P<name>[^<]+)</a>'
            for index, match in enumerate(re.finditer(pattern, section)):
                href = match.group("link").lstrip("/")
                if not href:
                    continue
                results.append(
                    {
                        "index": index,
                        "title": match.group("name").strip(),
                        "href": href,
                        "url": urllib.parse.urljoin(BASE_URL, href),
                    }
                )

    if not results and BeautifulSoup is not None:
        soup = BeautifulSoup(response, "html.parser")
        for index, container in enumerate(soup.find_all("div", class_="cerceve")):
            title_div = container.find("div", class_="aramadabaslik")
            if not title_div:
                continue
            link = title_div.find("a")
            if not link:
                continue
            href = (link.get("href") or "").lstrip("/")
            if not href:
                continue
            results.append(
                {
                    "index": index,
                    "title": (link.get("title") or link.text or "").strip(),
                    "href": href,
                    "url": urllib.parse.urljoin(BASE_URL, href),
                }
            )

    return results


def get_episodes_from_series(series_url):
    cached = _series_episodes_cache.get(series_url)
    if cached is not None:
        return [dict(row) for row in cached]

    response = _request("GET", series_url)
    if not response:
        return []

    show_type = None
    lang_match = re.search(r"lang=(dub|sub|cartoon)", series_url, re.IGNORECASE)
    if lang_match:
        show_type = lang_match.group(1).lower()

    start_pos = response.find('name="pid"')
    if start_pos == -1:
        return []
    end_pos = response.find("<!--CAT PAGE", start_pos)
    section = response[start_pos:end_pos] if end_pos != -1 else response[start_pos:]

    pattern = re.compile(
        r'<a href="(?P<link>[^"]+).*?(?:data-lang="(?P<type>[^"]+)")?>(?:<span>)?(?P<name>[^<]+)',
        re.DOTALL,
    )
    episodes = []
    for match in pattern.finditer(section):
        episode_type = (match.group("type") or "").lower()
        if show_type in ("sub", "dub") and episode_type in ("sub", "dub") and episode_type != show_type:
            continue

        href = match.group("link")
        title_text = html.unescape((match.group("name") or "").strip())
        if not href or not title_text:
            continue
        episodes.append(
            {
                "title": title_text,
                "href": href,
                "url": href if href.startswith("http") else urllib.parse.urljoin(BASE_URL, href),
                "episode_type": episode_type,
            }
        )
    _series_episodes_cache[series_url] = [dict(row) for row in episodes]
    return episodes


def _normalize_series_base_title(title):
    base = (title or "").strip()
    for suffix in (
        " english subbed",
        " english dubbed",
        " english dub",
        " subbed",
        " dubbed",
    ):
        if base.lower().endswith(suffix):
            base = base[:-len(suffix)].strip()
    return base


def _series_key(title):
    key = _normalize_series_base_title(html.unescape(title or "")).lower().replace("&", " and ")
    key = re.sub(r"['’`]", "", key)
    key = re.sub(r"[\W_]+", " ", key).strip()
    key = re.sub(r"\s(?:season \d+|\d+(?:st|nd|rd|th) season)$", "", key)
    return re.sub(r"^the ", "", key)


def _get_series_variants(series_results, titles, year=None):
    """Series pages for exactly this show; a "Title (year)" page or ".../title-year" link wins over a plain one."""
    keys = {_series_key(title) for title in titles} - {""}
    dated = {f"{key} {year}" for key in keys} if year else set()
    by_url = {row["url"]: (row, _series_key(row["title"])) for row in series_results}
    slugs = {url: _series_key(url.rstrip("/").rsplit("/", 1)[-1]) for url in by_url}
    return [row for url, (row, key) in by_url.items() if key in dated or slugs[url] in dated] or [
        row for row, key in by_url.values() if key in keys
    ]


def find_episode_match(episodes, target_season, target_episode, is_anime=False, absolute=None):
    """WCO names season 1 "Episode 3", later ones "Season 2 Episode 3", and some old cartoons "Episode 203"."""
    titles = [row["title"] for row in episodes]
    has_seasons = any(re.search(r"season\s+\d", title, re.IGNORECASE) for title in titles)
    coded = not is_anime and not any(re.match(r"episode\s+0*1(?!\d)", title, re.IGNORECASE) for title in titles)
    # Unseasoned numbers mean season 1, unless an anime page is numbered straight through.
    unseasoned_ok = target_season in (None, 1) or bool(target_season and is_anime and not has_seasons)
    if is_anime and not has_seasons and target_season not in (None, 0, 1) and absolute:
        target_episode = absolute

    matches = []
    for episode in episodes:
        title_text = episode["title"]
        if re.search(r"season\s+\d", title_text, re.IGNORECASE):
            if target_season is not None and re.search(
                rf"season\s+0*{target_season}\s+episode\s+(?:\d+\s*-\s*)?0*{target_episode}(?!\.?\d)", title_text, re.IGNORECASE
            ):
                matches.append(dict(episode, priority=1))
        elif coded and target_season and re.search(
            rf"episode\s+{target_season}{target_episode:02d}(?!\.?\d)", title_text, re.IGNORECASE
        ):
            matches.append(dict(episode, priority=1))
        elif unseasoned_ok and re.search(rf"episode\s+0*{target_episode}(?!\.?\d)", title_text, re.IGNORECASE):
            matches.append(dict(episode, priority=2))
        elif (
            unseasoned_ok
            and not re.search(r"episode\s+\d", title_text, re.IGNORECASE)
            and re.search(rf"\b{target_episode}\b", title_text)
        ):
            matches.append(dict(episode, priority=3))
    return sorted(matches, key=lambda row: row["priority"])


def _is_dub_episode(episode_data):
    episode_title = episode_data.get("title", "").lower()
    series_title = episode_data.get("series_title", "").lower()
    combined = f"{episode_title} {series_title}"
    sub_markers = ("english subbed", "english sub", " subbed")
    dub_markers = ("english dubbed", "english dub", " dubbed")
    if any(marker in combined for marker in sub_markers):
        return False
    if any(marker in combined for marker in dub_markers):
        return True
    return bool(re.search(r"\bdub(?:bed)?\b", combined) and not re.search(r"\bsub(?:bed)?\b", combined))


def episode_lang(episode_data):
    return "dub" if _is_dub_episode(episode_data) else "sub"


def _pick_sub_and_dub_episodes(episode_matches):
    picked = {}
    for match in episode_matches:
        lang = episode_lang(match)
        existing = picked.get(lang)
        if not existing or match.get("priority", 99) < existing.get("priority", 99):
            picked[lang] = match
    return list(picked.values())


def _pick_best_episode(episode_matches):
    if not episode_matches:
        return []
    return [min(episode_matches, key=lambda row: row["priority"])]


def find_episodes_for_show(search_titles, season, episode, split_langs=True, year=None, absolute=None):
    # The site's own lists need one request and check every alias; they miss some shows, so search is the fallback.
    lists = ("subbed-anime-list", "dubbed-anime-list") if split_langs else ("cartoon-list",)
    lookups = [partial(_show_list, name) for name in lists]
    lookups += [partial(search_series, title) for title in search_titles[:_MAX_SEARCHES]]
    tried = set()
    for lookup in lookups:
        variants = [
            row for row in _get_series_variants(lookup(), search_titles, year) if row["url"] not in tried
        ]
        tried.update(row["url"] for row in variants)
        all_episodes = []
        for series in variants:
            for row in get_episodes_from_series(series["url"]):
                row["series_title"] = series["title"]
                row["series_url"] = series["url"]
                all_episodes.append(row)

        matches = find_episode_match(all_episodes, season, episode, split_langs, absolute)
        if matches:
            return _pick_sub_and_dub_episodes(matches) if split_langs else _pick_best_episode(matches)
    return []


def _unescape_html_url(url):
    return html.unescape(url or "")


def _ensure_full_url(base_url, url):
    url = _unescape_html_url(url)
    if url.startswith(("http://", "https://")):
        return url
    if url.startswith("//"):
        return "https:" + url
    return urllib.parse.urljoin(base_url, url)


def _embed_api_origin(embed_url):
    parsed = urllib.parse.urlparse(embed_url)
    if parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/"
    return "https://embed.wcostream.com/"


def _find_embed_url(page_content, episode_url):
    # The free player goes first: vjs_iframe is often the Premium-only one on the same page.
    if 'uploads0" src=' in page_content:
        match = re.search(
            r'<iframe\s*id="(?:[a-zA-Z]+)uploads(?:[0-9]+)"\s*src="([^"]+)"',
            page_content,
            re.DOTALL,
        )
        if match:
            return _ensure_full_url(episode_url, match.group(1)), False

    if '"vjs_iframe"' in page_content:
        match = re.search(
            r'<iframe id="(?:[a-zA-Z0-9-]+)" class="vjs_iframe" rel="nofollow" src="([^"]+)"',
            page_content,
            re.DOTALL,
        )
        if match:
            return _ensure_full_url(episode_url, match.group(1)), True

    if '-js-0" src=' in page_content:
        match = re.search(
            r'<iframe\s*(?:rel="nofollow")?\s*id="(?:[a-zA-Z]+)\-js\-(?:[0-9]+)"\s*src="([^"]+)"',
            page_content,
            re.DOTALL,
        )
        if match:
            return _ensure_full_url(episode_url, match.group(1)), False

    embed_match = re.search(
        r'<iframe[^>]+src="((?:https?:)?//embed\.wcostream\.com/inc/embed/[^"]+)"',
        page_content,
        re.IGNORECASE,
    )
    if embed_match:
        return _ensure_full_url(episode_url, embed_match.group(1)), False

    embed_url_index = page_content.find('onclick="myFunction')
    if embed_url_index <= 0:
        embed_url_index = page_content.find('class="episode-descp"')
    if embed_url_index > 0:
        match = re.search(r'src="([^"]+)', page_content[embed_url_index:])
        if match:
            return _ensure_full_url(episode_url, match.group(1)), False

    skip_hosts = ("ads", "analytics", "disqus", "facebook", "twitter", "check-login")
    for iframe_url in re.findall(r'<iframe[^>]+src="([^"]+)"', page_content, re.IGNORECASE):
        if any(skip in iframe_url.lower() for skip in skip_hosts):
            continue
        return _ensure_full_url(episode_url, iframe_url), False

    return None, False


def _normalize_embed_player_url(embed_url):
    embed_url = _unescape_html_url(embed_url)
    parsed = urllib.parse.urlparse(embed_url)
    host = (parsed.netloc or "").lower()
    if host.endswith("vhs.wcostream.com") and "/video-js/" not in (parsed.path or ""):
        query = f"?{parsed.query}" if parsed.query else ""
        return f"https://vhs.wcostream.com/video-js/{query}"
    if "inc/embed/index.php" in embed_url:
        embed_url = embed_url.replace("inc/embed/index.php", "inc/embed/video-js-new.php")
    elif "inc/embed/video-js.php" in embed_url:
        embed_url = embed_url.replace("inc/embed/video-js.php", "inc/embed/video-js-new.php")
    return embed_url


def _resolve_api_url(player_html, embed_url):
    api_origin = _embed_api_origin(embed_url)
    if "getRedirectedUrl(videoUrl)" in player_html or 'getRedirectedUrl("' in player_html:
        match = re.search(r'\$\.getJSON\("([^"]+)"', player_html, re.DOTALL)
        if match:
            path = match.group(1)
            source_url = path if path.startswith("http") else urllib.parse.urljoin(api_origin, path.lstrip("/"))
            if "json" not in source_url:
                source_url += "&json" if "?" in source_url else "?json"
            return source_url

    match = re.search(r'"(/inc/embed/getvidlink[^"]+)', player_html, re.DOTALL)
    if match:
        return urllib.parse.urljoin(api_origin, match.group(1).lstrip("/"))
    return None


def _quality_from_label(label):
    label = (label or "").lower()
    if "1080" in label or "fhd" in label:
        return "1080p", 3
    if "720" in label or label == "hd":
        return "720p", 2
    return "SD", 1


def _stream_candidates_from_player(player_html, embed_url, is_m3u8_player=False):
    if "high volume of requests" in player_html:
        return []

    candidates = []

    if "getvid?evid" in player_html or 'getRedirectedUrl("' in player_html:
        source_url = _resolve_api_url(player_html, embed_url)
        if source_url:
            api_headers = {
                "Accept": "*/*",
                "Referer": embed_url,
                "X-Requested-With": "XMLHttpRequest",
                "User-Agent": WCO_UA,
            }
            server_resp = _request("GET", source_url, headers=api_headers, use_cache=False)
            if server_resp:
                try:
                    json_data = json.loads(server_resp)
                except (ValueError, TypeError):
                    json_data = {}
                server_base = (json_data.get("server") or "").rstrip("/")
                for label, key in (("FHD", "fhd"), ("HD", "hd"), ("SD", "enc")):
                    token = json_data.get(key)
                    if server_base and token:
                        quality, rank = _quality_from_label(label)
                        candidates.append(
                            {
                                "url": f"{server_base}/getvid?evid={token}",
                                "quality": quality,
                                "rank": rank,
                                "referer": embed_url,
                            }
                        )
                cdn_backup = json_data.get("cdn")
                token = json_data.get("fhd") or json_data.get("hd") or json_data.get("enc")
                if cdn_backup and token:
                    candidates.append(
                        {
                            "url": f"{cdn_backup.rstrip('/')}/getvid?evid={token}",
                            "quality": "720p",
                            "rank": 2,
                            "referer": embed_url,
                        }
                    )

    if not candidates:
        source_match = re.search(r'<source\s*src="([^"]+)"', player_html, re.DOTALL)
        if source_match:
            candidates.append(
                {
                    "url": source_match.group(1),
                    "quality": "1080p",
                    "rank": 3,
                    "referer": embed_url,
                }
            )
        else:
            redirect_match = re.search(r'getRedirectedUrl\("([^"]+)', player_html, re.DOTALL)
            if redirect_match:
                candidates.append(
                    {
                        "url": redirect_match.group(1),
                        "quality": "1080p",
                        "rank": 3,
                        "referer": embed_url,
                    }
                )

    if not candidates:
        sources_block = re.search(r"sources:\s*?\[(.*?)\]", player_html, re.DOTALL)
        if sources_block:
            stream_pattern = re.compile(r'\{\s*?file:\s*?"(.*?)"(?:,\s*?label:\s*?"(.*?)")?')
            for source_match in stream_pattern.finditer(sources_block.group(1)):
                label = source_match.group(2) or "Stream"
                quality, rank = _quality_from_label(label)
                candidates.append(
                    {
                        "url": source_match.group(1),
                        "quality": quality,
                        "rank": rank,
                        "referer": embed_url,
                    }
                )

    if is_m3u8_player and not candidates:
        tools.log("wco: m3u8 player detected but no stream candidates found", "info")

    candidates.sort(key=lambda row: row.get("rank", 0), reverse=True)
    return candidates


def _premium_workaround_check(page_content, episode_url):
    playlist_matches = re.findall(r'href="([^"]*playlist-cat-jw[^"]*)"', page_content)
    for playlist_path in playlist_matches:
        playlist_url = (
            playlist_path
            if playlist_path.startswith("http")
            else urllib.parse.urljoin(episode_url, playlist_path)
        )
        playlist_resp = _request("GET", playlist_url)
        if not playlist_resp:
            continue
        rss_url_match = re.search(r"<link[^>]*>([^<]+)</link>", playlist_resp)
        if rss_url_match:
            video_url = rss_url_match.group(1).strip()
            if video_url.startswith("http"):
                return {
                    "url": video_url,
                    "quality": "1080p",
                    "rank": 3,
                    "referer": episode_url,
                }
    return None


def is_premium_only(episode_url):
    """True when the page loads but offers no player to free visitors."""
    page_content = _request("GET", episode_url)
    return bool(page_content) and "Premium Users" in page_content and not _find_embed_url(page_content, episode_url)[0]


def resolve_episode_page(episode_url):
    """Resolve a WCO episode page to the best playable stream URL + headers."""
    page_content = _request("GET", episode_url, use_cache=False)
    if not page_content:
        return None

    premium = _premium_workaround_check(page_content, episode_url)
    if premium:
        return premium

    embed_url, is_m3u8_player = _find_embed_url(page_content, episode_url)
    if not embed_url:
        tools.log(f"wco: no embed url on {episode_url}", "info")
        return None

    player_url = _normalize_embed_player_url(embed_url)
    player_html = _request(
        "GET",
        player_url,
        headers={"Referer": episode_url},
        use_cache=False,
    )
    if not player_html:
        return None

    candidates = _stream_candidates_from_player(player_html, player_url, is_m3u8_player)
    if not candidates:
        tools.log(f"wco: no stream candidates for {episode_url}", "info")
        return None

    best = candidates[0]
    play_url = best["url"]
    if "getvid" in play_url and ".m3u8" not in (play_url or "").lower():
        redirected = wco_http.solve_media_redirect(
            play_url,
            headers={
                "User-Agent": WCO_UA,
                "Referer": BASE_URL,
            },
        )
        if redirected:
            play_url = redirected

    return {
        "url": play_url,
        "quality": best.get("quality", "1080p"),
        "referer": best.get("referer") or player_url,
    }


def build_search_titles(simple_info, all_info=None):
    titles = []
    seen = set()

    def add(value):
        value = (value or "").strip()
        if not value:
            return
        key = value.lower()
        if key in seen:
            return
        seen.add(key)
        titles.append(value)

    info = (all_info or {}).get("info", {})
    add(simple_info.get("show_title"))
    add(info.get("tvshowtitle"))
    for alias in simple_info.get("show_aliases") or []:
        add(alias)
    cleaned = _clean_title(simple_info.get("show_title") or info.get("tvshowtitle"))
    add(cleaned)
    return titles
