# -*- coding: utf-8 -*-
"""Re:ANIME (reanime.cz): servers by AniList id, streams from its FlixCloud player."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from providerModules.a4kEmbeds import request as http
from providerModules.a4kEmbeds.core import playlist_quality, tools
from providerModules.a4kEmbeds.crypto.pyaes.aes import AESModeOfOperationCBC
from providerModules.a4kEmbeds.wasm.mini import Module

_SITE = "https://reanime.cz/"
_PLAYER = "https://flixcloud.cc"
_TIMEOUT = 10


def playback_headers():
    return {
        "User-Agent": http._DEFAULT_HEADERS["User-Agent"],
        "Referer": _PLAYER + "/",
        "Origin": _PLAYER,
    }


def get_servers(anilist_id, episode):
    response = http.get(f"{_SITE}api/flix/{anilist_id}/{episode}", headers={"Referer": _SITE}, timeout=_TIMEOUT)
    if response.status_code >= 400:
        return []
    return response.json().get("servers") or []


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _field(page, name):
    """String value of ``name`` in the page's inline JavaScript data."""
    match = re.search(r'[{,]"?' + re.escape(name) + r'"?:("(?:[^"\\]|\\.)*")', page)
    if not match:
        raise ValueError(f"reanime: player field {name} is missing, the site changed its player")
    return json.loads(match.group(1))


def _mix(program, seed, *parts):
    """Run the page's own key mixer. Returns (mixed key, playlist key)."""
    module = Module(program)
    size, base = len(parts[0]), 1000
    for index, part in enumerate(parts):
        module.memory[base + index * size : base + index * size + len(part)] = part
    out = base + 3 * size
    module.call("_s", int(seed[:8], 16))
    module.call("_r", base, base + size, base + 2 * size, out, size)
    mixed = bytes(module.memory[out : out + size])
    start = module.call("_c")
    return mixed, bytes(module.memory[start : start + 32])


def _aes_key(mixed, seed):
    derived = hashlib.pbkdf2_hmac("sha256", mixed, seed.encode("utf-8"), 1000, 32)
    return hashlib.sha256(bytes(b ^ ord(seed[i % len(seed)]) for i, b in enumerate(derived))).digest()


def _decrypt_url(key, iv, data):
    aes = AESModeOfOperationCBC(key, iv)
    plain = b"".join(aes.decrypt(data[i : i + 16]) for i in range(0, len(data), 16))
    return plain[: -plain[-1]].decode("utf-8")


def _readable_playlist(text, key):
    if text.startswith("#EXTM3U"):
        return text
    raw = base64.b64decode(text.strip())
    text = bytes(b ^ key[i % len(key)] for i, b in enumerate(raw)).decode("utf-8", "replace")
    if not text.startswith("#EXTM3U"):
        raise ValueError("reanime: playlist could not be read")
    return text


def _subtitles(page):
    block = re.search(r"[{,]subtitles:(\[.*?\])", page, re.S)
    rows = re.findall(r'\{url:("[^"]+"),language:("(?:[^"\\]|\\.)*"),format:"(\w+)"', page if block else "")
    return [{"url": json.loads(url), "label": json.loads(label), "format": kind} for url, label, kind in rows]


def open_player(embed_url):
    """Return {"url", "key", "master", "subtitles"} for a FlixCloud embed link."""
    response = http.get(embed_url, headers={"Referer": _SITE}, timeout=_TIMEOUT)
    if response.status_code >= 400:
        raise ValueError(f"reanime: player page answered {response.status_code}")
    page = response.text
    seed = _field(page, "obfuscation_seed")
    names = seed
    for index in range(3):
        names = _sha(names + str(index))
    second = names
    for index in range(3):
        second = _sha(second + str(index))

    token = _field(page, f"{names[48:64]}_{names[56:64]}")
    reply = http.get(f"{_PLAYER}/api/m3u8/{token}", headers={"Referer": embed_url}, timeout=_TIMEOUT)
    if reply.status_code >= 400:
        raise ValueError(f"reanime: playback token answered {reply.status_code}")
    reply = reply.json()

    decode = base64.b64decode
    mixed, playlist_key = _mix(
        decode(_field(page, "w_payload")),
        seed,
        decode(_field(page, f"kf_{names[8:16]}")),
        decode(_field(page, f"{second[:16]}_{second[16:24]}")),
        decode(reply[_sha(token + "key")[:10]]),
    )
    url = _decrypt_url(
        _aes_key(mixed, seed),
        decode(_field(page, f"ivf_{names[16:24]}")),
        decode(reply[_sha(token + "vid")[:10]]),
    )
    return {
        "url": url,
        "key": playlist_key,
        "master": _fetch_playlist(url, playlist_key),
        "subtitles": _subtitles(page),
    }


def _fetch_playlist(url, key):
    response = http.get(url, headers=playback_headers(), timeout=_TIMEOUT)
    if response.status_code >= 400:
        raise ValueError(f"reanime: playlist answered {response.status_code}")
    return _readable_playlist(response.text, key)


def quality(player):
    return playlist_quality(player["master"])


def audio_languages(player):
    return re.findall(r'#EXT-X-MEDIA:TYPE=AUDIO[^\n]*?LANGUAGE="([^"]+)"', player["master"])


def _keep_audio(master, dub):
    """Leave only the picked language, so Kodi's audio preference cannot play the other one."""
    is_dub = lambda line: 'LANGUAGE="en' in line
    lines = master.splitlines()
    audio = [line for line in lines if line.startswith("#EXT-X-MEDIA:TYPE=AUDIO")]
    wanted = [line for line in audio if is_dub(line) == dub] or audio
    kept = []
    for line in lines:
        if line in audio:
            if line not in wanted:
                continue
            line = line.replace("DEFAULT=NO", "DEFAULT=YES") if line == wanted[0] else line
        kept.append(line)
    return "\n".join(kept) + "\n"


def readable_playlists(player, dub=False):
    """{file name: text} of every playlist in clear; "master.m3u8" links to the others."""
    master = _keep_audio(player["master"], dub)
    links = re.findall(r'URI="([^"]+)"', master) + [
        line for line in master.splitlines() if line and not line.startswith("#")
    ]
    urls = {link: urllib.parse.urljoin(player["url"], link) for link in links}
    with ThreadPoolExecutor(max_workers=4) as pool:
        texts = list(pool.map(lambda url: _fetch_playlist(url, player["key"]), urls.values()))

    files = {}
    for index, ((link, url), text) in enumerate(zip(urls.items(), texts)):
        text = re.sub(r'URI="([^"]+)"', lambda m, base=url: f'URI="{urllib.parse.urljoin(base, m.group(1))}"', text)
        text = "\n".join(
            urllib.parse.urljoin(url, line) if line and not line.startswith("#") else line for line in text.splitlines()
        )
        files[f"{index}.m3u8"] = text + "\n"
        master = master.replace(f'URI="{link}"', f'URI="{index}.m3u8"')
        master = re.sub(r"(?m)^" + re.escape(link) + r"$", f"{index}.m3u8", master)
    files["master.m3u8"] = master
    tools.log(f"reanime: {len(files)} playlist(s) ready", "debug")
    return files
