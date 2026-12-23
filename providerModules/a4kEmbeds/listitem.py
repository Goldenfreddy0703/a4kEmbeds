# -*- coding: utf-8 -*-
"""Build Kodi ListItems for embed/HLS playback."""

from __future__ import annotations

import os
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import xbmcgui
import xbmcvfs

from providerModules.a4kEmbeds import request as http
from providerModules.a4kEmbeds.hls_time import shift_subtitles


def split_stream_url(url_with_headers):
    """Split Otaku-style ``url|Referer=...&User-Agent=...`` strings."""
    if not url_with_headers or "|" not in url_with_headers:
        return url_with_headers, {}
    url, query = url_with_headers.split("|", 1)
    headers = {}
    for part in query.split("&"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        headers[key] = urllib.parse.unquote_plus(value)
    return url, headers


_SUB_LABEL_CODES = {
    "english": "eng",
    "arabic": "ara",
    "french": "fre",
    "german": "ger",
    "italian": "ita",
    "portuguese": "por",
    "russian": "rus",
    "spanish": "spa",
    "japanese": "jpn",
    "chinese": "chi",
    "dutch": "dut",
    "hindi": "hin",
    "indonesian": "ind",
    "korean": "kor",
    "malay": "may",
    "polish": "pol",
    "thai": "tha",
    "turkish": "tur",
    "vietnamese": "vie",
}

# Kodi shows the file name as the track name, so each file is named after its label.
_SUBTITLE_DIR = "special://temp/a4kEmbeds_subs/"

_VTT_TIME_RE = re.compile(
    r"(?P<start>\d{1,2}:\d{2}(?::\d{2})?\.\d{3})\s*-->\s*(?P<end>\d{1,2}:\d{2}(?::\d{2})?\.\d{3})"
)


def _normalize_vtt_timestamp(timestamp):
    parts = (timestamp or "").strip().split(":")
    if len(parts) == 2:
        minutes, seconds = parts
        return f"00:{minutes.zfill(2)}:{seconds}"
    return timestamp.strip()


def _vtt_timestamp_to_srt(timestamp):
    normalized = _normalize_vtt_timestamp(timestamp)
    if "." not in normalized:
        return f"{normalized},000"
    main, fraction = normalized.rsplit(".", 1)
    return f"{main},{fraction[:3].ljust(3, '0')}"


def _strip_subtitle_markup(text):
    text = re.sub(r"<[^>]+>", "", text or "")
    return text.replace("&nbsp;", " ").strip()


def vtt_to_srt(content):
    """Convert MegaPlay WebVTT cues to SRT (Kodi renders SRT more reliably)."""
    text = re.sub(r"\r\n?", "\n", content or "")
    cues = []

    for match in _VTT_TIME_RE.finditer(text):
        start = _vtt_timestamp_to_srt(match.group("start"))
        end = _vtt_timestamp_to_srt(match.group("end"))
        body_start = match.end()
        next_match = _VTT_TIME_RE.search(text, body_start)
        body_end = next_match.start() if next_match else len(text)
        body = text[body_start:body_end].strip("\n")

        lines = []
        for line in body.split("\n"):
            stripped = line.strip()
            if not stripped:
                if lines:
                    break
                continue
            if stripped.startswith("NOTE") or stripped.startswith("STYLE"):
                continue
            lines.append(_strip_subtitle_markup(stripped))

        cue_text = "\n".join(line for line in lines if line).strip()
        if cue_text:
            cues.append((start, end, cue_text))

    if not cues:
        return ""

    blocks = []
    for index, (start, end, cue_text) in enumerate(cues, 1):
        blocks.extend([str(index), f"{start} --> {end}", cue_text, ""])
    return "\n".join(blocks).strip() + "\n"


def _subtitle_language(track):
    sub_url = track.get("file") or ""
    match = re.search(r"/([a-z]{3})-\d+\.vtt", sub_url, re.I)
    if match:
        return match.group(1).lower()
    label = (track.get("label") or "").strip().lower()
    for keyword, code in _SUB_LABEL_CODES.items():
        if keyword in label:
            return code
    return "und"


def _save_subtitles(files):
    """Write [(file name, bytes)], drop the previous video's files and return the Kodi paths.

    Files already there stay untouched: when a source is opened twice, Kodi may be reading them.
    """
    folder = xbmcvfs.translatePath(_SUBTITLE_DIR)
    os.makedirs(folder, exist_ok=True)
    for name, content in files:
        path = os.path.join(folder, name)
        if os.path.exists(path):
            with open(path, "rb") as handle:
                if handle.read() == content:
                    continue
        with open(path, "wb") as handle:
            handle.write(content)
    names = [name for name, _ in files]
    for old in set(os.listdir(folder)) - set(names):
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass  # still open in the player, the next video removes it
    return [_SUBTITLE_DIR + name for name in names]


def _subtitle_filename(track, extension, used):
    """"English (Signs & Songs)" -> "Signs & Songs.eng.ass"; Kodi adds the language itself."""
    label, language = (track.get("label") or "").strip(), _subtitle_language(track)
    name, _, detail = label.partition(" (")
    detail = detail.rpartition(")")[0]
    if language == "und":
        name = label
    elif detail and not re.match(r"Track \d+", detail):
        name = detail
    name = name.encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^\w &+@()\[\]-]+", " ", name).strip() or "Subtitle"
    unique, number = name, 1
    while (unique, language) in used:
        number += 1
        unique = f"{name} {number}"
    used.add((unique, language))
    return f"{unique}.{language}.{extension}"


def download_megaplay_subtitles(tracks, referer_root, delay=0):
    """Download MegaPlay VTT tracks to special://temp and return Kodi subtitle paths."""
    if not tracks:
        return []

    tracks = sorted(
        tracks,
        key=lambda track: (not bool(track.get("default")), (track.get("label") or "").lower()),
    )

    headers = {
        "User-Agent": "iPad",
        "Referer": referer_root,
        "Origin": referer_root.rstrip("/"),
    }
    files, used = [], set()

    for track in tracks:
        sub_url = track.get("file")
        if not sub_url:
            continue
        response = http.get(sub_url, headers=headers)
        if response is None or getattr(response, "status_code", 500) >= 400:
            continue
        content = getattr(response, "text", "") or ""
        if not content.strip():
            continue

        srt_content = vtt_to_srt(content)
        if not srt_content.strip():
            continue

        files.append((_subtitle_filename(track, "srt", used), shift_subtitles(srt_content.encode("utf-8"), delay)))

    return _save_subtitles(files)


def download_subtitles(tracks, headers, delay=0):
    """Save ready-made subtitle files ({"url", "label", "format"}) and return their Kodi paths, in order.

    ``delay`` is the stream's start time, see hls_time.
    """

    def fetch(track):
        try:
            response = http.get(track["url"], headers=headers, timeout=10)
            return response.content if response.status_code < 400 else None
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        contents = list(pool.map(fetch, tracks))
    used = set()
    return _save_subtitles(
        [
            (_subtitle_filename(track, track["format"], used), shift_subtitles(content, delay))
            for track, content in zip(tracks, contents)
            if content
        ]
    )


def build_playable_listitem(url, headers=None, subtitle_paths=None):
    lower = (url or "").lower()
    if ".m3u8" in lower:
        return build_hls_listitem(url, headers, subtitle_paths=subtitle_paths)

    play_path = url
    if headers and "|" not in (url or ""):
        header_text = _format_headers_isa(headers)
        if header_text:
            play_path = f"{url}|{header_text}"

    item = xbmcgui.ListItem(path=play_path, offscreen=True)
    item.setContentLookup(False)
    item.setProperty("isFolder", "false")
    item.setProperty("isPlayable", "true")
    if subtitle_paths:
        item.setSubtitles(subtitle_paths)

    return item


def build_hls_listitem(url, headers=None, subtitle_paths=None):
    """Return a ListItem configured for Inputstream Adaptive HLS."""
    item = xbmcgui.ListItem(path=url, offscreen=True)
    item.setContentLookup(False)
    item.setProperty("isFolder", "false")
    item.setProperty("isPlayable", "true")
    item.setMimeType("application/x-mpegURL")

    item.setProperty("inputstream", "inputstream.adaptive")
    item.setProperty("inputstream.adaptive.manifest_type", "hls")

    header_text = _format_headers_isa(headers)
    if header_text:
        item.setProperty("inputstream.adaptive.stream_headers", header_text)
        item.setProperty("inputstream.adaptive.manifest_headers", header_text)
        item.setProperty("inputstream.adaptive.stream_params", header_text)

    if subtitle_paths:
        item.setSubtitles(subtitle_paths)

    return item


def _format_headers_isa(headers):
    """Format headers for inputstream.adaptive (Otaku-style key=value&...)."""
    if not headers:
        return ""
    if isinstance(headers, str):
        text = headers.strip()
        if "\r\n" in text or (": " in text and "=" not in text.split("&", 1)[0]):
            parsed = {}
            for line in text.replace("\r\n", "\n").split("\n"):
                if ": " in line:
                    key, value = line.split(": ", 1)
                    parsed[key.strip()] = value.strip()
            return urllib.parse.urlencode(parsed)
        return text
    if isinstance(headers, dict):
        return urllib.parse.urlencode(
            {key: value for key, value in headers.items() if value is not None}
        )
    return ""
