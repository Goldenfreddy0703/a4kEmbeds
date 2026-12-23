# -*- coding: utf-8 -*-
"""Re:ANIME adaptive provider (AniList id, sub and dub, separate subtitles)."""

from __future__ import annotations

from providerModules.a4kEmbeds import reanime_api
from providerModules.a4kEmbeds.core import int_field, tools
from providerModules.a4kEmbeds.hls_time import start_time
from providerModules.a4kEmbeds.listitem import build_hls_listitem, download_subtitles


def _anilist_id(simple_info, item):
    item = item or {}
    info = item.get("info") or {}
    for source in (simple_info, item.get("_parent_show_info"), info.get("show_info"), info):
        source = source or {}
        found = int_field(source, "anilist_id") or int_field(source.get("ids"), "anilist", "anilist_id")
        if found:
            return found
    return None


def _find(anilist_id, episode, label):
    if not anilist_id:
        tools.log("reanime: missing anilist id", "info")
        return []
    # Every server of an episode plays the same file; hardsubs only matter when nothing else exists.
    servers = sorted(reanime_api.get_servers(anilist_id, episode), key=lambda row: bool(row.get("hardsub")))
    links = {}
    for row in servers:
        if row.get("dataLink") and row.get("dataType") in ("sub", "dub"):
            links.setdefault(row["dataType"], row["dataLink"])

    players, results = {}, []
    for lang, link in links.items():
        if link not in players:
            players[link] = reanime_api.open_player(link)
        languages = reanime_api.audio_languages(players[link])
        if lang == "dub" and languages and not any(code.startswith("en") for code in languages):
            continue
        results.append(
            {
                "release_title": f"{label} [Re:ANIME {lang.upper()}]",
                "quality": reanime_api.quality(players[link]),
                "url": link,
                "reanime_lang": lang,
                "info": {"REANIME", lang.upper()},
            }
        )
    tools.log(f"reanime: {len(results)} source(s) for anilist={anilist_id} ep={episode}", "info")
    return results


class sources:
    def episode(self, simple_info, all_info, **kwargs):
        # Simkl numbers anime like AniDB, per season, as this site does. absolute_number is TVDB's.
        episode = int_field(simple_info, "simkl_episode", "alternative_episode", "simkl_episode_number")
        # Specials have their own AniList id, episode 1 of this one would be the wrong video.
        if not episode or int_field(simple_info, "season_number") == 0:
            return []
        title = simple_info.get("show_title") or "Anime"
        return _find(_anilist_id(simple_info, all_info), episode, f"{title} - Ep {episode}")

    def movie(self, title, year, imdb_id=None, **kwargs):
        item = kwargs.get("info") or {}
        if (int_field(item.get("info"), "anime_part") or 1) > 1:
            return []
        return _find(_anilist_id(kwargs.get("simple_info") or {}, item), 1, f"{title} ({year})")


def _pick_subtitles(tracks, dub):
    """Kodi shows the first one: full English subtitles. A dub only gets the translated signs and songs."""

    def is_signs(track):
        return any(word in track["label"].lower() for word in ("sign", "song", "forced"))

    # .sup files are pictures, large and slow to load.
    tracks = [track for track in tracks if track["format"] in ("ass", "ssa", "srt", "vtt")]
    if dub:
        tracks = [track for track in tracks if is_signs(track)]
    return sorted(
        tracks,
        key=lambda track: (
            not track["label"].startswith("English"),
            is_signs(track),
            "dubtitle" in track["label"].lower(),
        ),
    )


def get_listitem(source):
    # Imported here: it needs Kodi, scraping does not.
    from providerModules.a4kEmbeds.playlist_server import serve

    dub = source.get("reanime_lang") == "dub"
    player = reanime_api.open_player(source["url"])
    files = reanime_api.readable_playlists(player, dub=dub)
    headers = reanime_api.playback_headers()
    tracks = _pick_subtitles(player["subtitles"], dub)
    # The last playlist is always a video one, its links are absolute.
    video = files[f"{len(files) - 2}.m3u8"]
    delay = start_time(video, player["url"], headers) if tracks else 0
    subtitles = download_subtitles(tracks, headers, delay)
    return build_hls_listitem(serve(files) + "master.m3u8", headers, subtitle_paths=subtitles)
