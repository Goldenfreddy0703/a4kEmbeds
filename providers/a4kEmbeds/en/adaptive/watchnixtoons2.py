# -*- coding: utf-8 -*-
"""WatchNixtoons2 adaptive provider (wcostream.tv)."""

from __future__ import annotations

from providerModules.a4kEmbeds import wco_api
from providerModules.a4kEmbeds.core import int_field, tools
from providerModules.a4kEmbeds.listitem import build_playable_listitem


def _is_anime_scrape(simple_info):
    if simple_info.get("isanime"):
        return True
    if simple_info.get("mal_id") or simple_info.get("anidb_id"):
        return True
    return bool(simple_info.get("simkl_episode_number"))


def _scrape_coordinates(simple_info):
    """(season, episode, absolute): WCO's seasons follow TVDB; absolute is for anime pages numbered straight through."""
    season = int_field(simple_info, "tvdb_season_number", "season_number", "alternative_season")
    episode = int_field(
        simple_info, "tvdb_episode_number", "episode_number", "alternative_episode", "simkl_episode_number"
    )
    tmdb_season, tmdb_episode = int_field(simple_info, "tmdb_season"), int_field(simple_info, "tmdb_episode")
    if tmdb_season == 0:
        season = 0  # Prism hands TVDB specials over as season 1
    absolute = int_field(simple_info, "simkl_episode_number", "alternative_episode", "absolute_number")
    if tmdb_season == 1 and tmdb_episode:
        absolute = tmdb_episode
    return season, episode or absolute or 1, absolute


def _build_source(show_title, episode, episode_url, *, season=None, lang=None, is_anime=False, quality="1080p"):
    if is_anime:
        tag = "DUB" if lang == "dub" else "SUB"
        release_title = f"{show_title} - Ep {episode} [WCO {tag}]"
        info = {"WCO", tag}
    else:
        season_part = f"S{season}" if season is not None else ""
        release_title = f"{show_title} - {season_part}E{episode} [WCO]"
        info = {"WCO"}

    return {
        "release_title": release_title,
        "quality": quality,
        "url": episode_url,
        "referer": wco_api.BASE_URL,
        "info": info,
        "wco": True,
    }


class sources:
    def episode(self, simple_info, all_info, **kwargs):
        season, episode, absolute = _scrape_coordinates(simple_info)
        is_anime = _is_anime_scrape(simple_info)
        show_title = (
            simple_info.get("show_title")
            or (all_info or {}).get("info", {}).get("tvshowtitle")
            or "Unknown"
        )

        search_titles = wco_api.build_search_titles(simple_info, all_info)
        if not search_titles:
            tools.log("watchnixtoons2: no search titles", "info")
            return []

        matches = wco_api.find_episodes_for_show(
            search_titles,
            season,
            episode,
            split_langs=is_anime,
            year=simple_info.get("year"),
            absolute=absolute,
        )
        matches = [match for match in matches if not wco_api.is_premium_only(match["url"])]
        if not matches:
            tools.log(
                f"watchnixtoons2: no free episodes for '{show_title}' S{season}E{episode}",
                "info",
            )
            return []

        results = []
        for match in matches:
            lang = wco_api.episode_lang(match) if is_anime else None
            source = _build_source(
                show_title,
                episode,
                match["url"],
                season=season,
                lang=lang,
                is_anime=is_anime,
            )
            if source:
                results.append(source)

        tools.log(f"watchnixtoons2: {len(results)} source(s) for ep {episode}", "info")
        return results

    def movie(self, title, year, imdb_id=None, **kwargs):
        return []


def get_listitem(source):
    episode_url = source.get("url")
    if not episode_url:
        raise Exception("watchnixtoons2: empty episode url")

    resolved = wco_api.resolve_episode_page(episode_url)
    if not resolved or not resolved.get("url"):
        raise Exception(f"watchnixtoons2: failed to resolve {episode_url}")

    play_url = resolved["url"]
    referer = resolved.get("referer") or wco_api.BASE_URL
    headers = {
        "User-Agent": wco_api.WCO_UA,
        "Referer": referer,
        "Accept": "video/webm,video/ogg,video/*;q=0.9,application/ogg;q=0.7,audio/*;q=0.6,*/*;q=0.5",
    }
    return build_playable_listitem(play_url, headers)
