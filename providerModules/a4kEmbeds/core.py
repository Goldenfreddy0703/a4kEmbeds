# -*- coding: utf-8 -*-
"""Shared utilities for a4kEmbeds providers."""

from __future__ import annotations

import os
import re


class tools:
    @staticmethod
    def log(message, level="debug"):
        try:
            import xbmc

            xbmc.log(f"[a4kEmbeds] {message}", getattr(xbmc, f"LOG{level.upper()}", xbmc.LOGDEBUG))
        except Exception:
            pass

    @staticmethod
    def get_setting(setting_id, default=""):
        try:
            import xbmcaddon

            return xbmcaddon.Addon().getSetting(setting_id) or default
        except Exception:
            return default

    @staticmethod
    def get_bool_setting(setting_id, default=False):
        value = tools.get_setting(setting_id, "false" if not default else "true")
        return str(value).lower() in ("true", "1", "yes", "on")


def int_field(simple_info, *keys):
    """First of ``keys`` holding a number, else None."""
    for key in keys:
        try:
            return int((simple_info or {}).get(key))
        except (TypeError, ValueError):
            continue
    return None


def tmdb_numbers(simple_info):
    """(season, episode) for sites indexed by TMDB id: Simkl's TMDB mapping (Frieren S2E1 is TMDB S1E29), else TVDB's."""
    season, episode = int_field(simple_info, "tmdb_season"), int_field(simple_info, "tmdb_episode")
    if season is not None and episode is not None:
        return season, episode
    season = int_field(simple_info, "tvdb_season_number", "season_number", "alternative_season")
    episode = int_field(
        simple_info,
        "tvdb_episode_number",
        "episode_number",
        "alternative_episode",
        "simkl_episode_number",
        "absolute_number",
    )
    return season or 1, episode or 1


def playlist_quality(playlist, url=""):
    """Best quality in an HLS playlist; one without resolutions falls back to the "1080p" in its URL."""
    sizes = [(int(w), int(h)) for w, h in re.findall(r"RESOLUTION=(\d+)x(\d+)", playlist)]
    if not sizes:
        named = re.search(r"(\d{3,4})p\b", url)
        sizes = [(0, int(named.group(1)))] if named else [(0, 0)]
    width, height = max(sizes)
    # Width counts too: a 1080p widescreen film is 1920x800.
    for label, min_width, min_height in (("4K", 3000, 2000), ("1080p", 1900, 1080), ("720p", 1200, 720)):
        if width >= min_width or height >= min_height:
            return label
    return "SD"


def get_all_relative_py_files(init_file):
    """Return provider module names next to an adaptive package __init__.py."""
    folder = os.path.dirname(os.path.abspath(init_file))
    names = []
    for name in os.listdir(folder):
        if not name.endswith(".py"):
            continue
        if name in ("__init__.py",):
            continue
        names.append(name[:-3])
    return sorted(names)
