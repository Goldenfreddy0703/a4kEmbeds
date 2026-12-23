# -*- coding: utf-8 -*-
"""Offline checks for the Re:ANIME player code (run: python -m tests.test_reanime)."""

import base64
import os
import sys
import tempfile
from unittest import mock

from providerModules.a4kEmbeds import reanime_api

# Recorded from one real player page; "mixed" and "playlist_key" are what a browser computed.
_PROGRAM = (
    "AGFzbQEAAAABEQNgAX8AYAV/f39/fwBgAAF/AwQDAAECBQMBAAEGBgF/AUEACwcZBAZtZW1vcnkCAAJfcwAAAl9yAAECX2MAAgrV"
    "AQMGACAAJAALjQEBA39BACEFA0ACQCAFIARPDQAgACAFai0AACABIAVqLQAAcyACIAVqLQAAcyEGIAZBAXRB/wFxIAZBB3ZyIQYg"
    "BkEXcyEGIAZBOWpB/wFxIQYgBkEFdEH/AXEgBkEDdnIhBiAFQQNsIwBqQf8BcSEHIAYgB3MhBiADIAVqIAY6AAAgBUEBaiEFDAEL"
    "Cws9AQF/QQAhAANAAkAgAEEgTw0AQZAQIABqQdAPIABqLQAAQfAPIABqLQAAczoAACAAQQFqIQAMAQsLQZAQCwtHAQBB0A8LQDFu"
    "oSGaJeHYEvJGT89pdcped8MSWUTWhSFfCwBQjsPPMMda6TSqxuuzgyydBWVFzQeVShRkBWT8DkyswFUlaQA="
)
_SEED = "62f036d7"
_PARTS = (
    "f7e54ad4a8dae0345594feacc2c4e6d59f961b73163f8280784db5ec27b0db7a",
    "69e8680488ab7403e6dea8a762abecc83b110e14ed03f0d4abe8bc153090e806",
    "6148ff9ded03e907b5f03ad0cc8a1f2c46d34e630976d36ef9b14beaaf55e6a1",
)
_MIXED = "f30061385b632dfa6581f4c3fa5ccfd16615561b7681a88f902dbc65d8e88f88"
_PLAYLIST_KEY = "01a9fbc8ae8f2733a1716ad2ca0c300759e289063d41b2792f13a7c005abaacf"

_MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",LANGUAGE="jpn",NAME="Native",DEFAULT=YES,URI="a/native.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",LANGUAGE="eng",NAME="English",DEFAULT=NO,URI="a/english.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=5184,RESOLUTION=1920x1080,AUDIO="audio"
a/video.m3u8
"""
_MEDIA = '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n#EXTINF:4,\nhttps://cdn.test/seg-0.png\n#EXTINF:4,\nseg-1.png\n'


def test_key_mixer():
    mixed, key = reanime_api._mix(base64.b64decode(_PROGRAM), _SEED, *[bytes.fromhex(part) for part in _PARTS])
    assert (mixed.hex(), key.hex()) == (_MIXED, _PLAYLIST_KEY)


def test_playlists():
    key = bytes(range(1, 33))
    scrambled = base64.b64encode(bytes(b ^ key[i % 32] for i, b in enumerate(_MEDIA.encode()))).decode()
    assert reanime_api._readable_playlist(scrambled, key) == _MEDIA

    fetched = []
    original, reanime_api._fetch_playlist = reanime_api._fetch_playlist, lambda url, _key: fetched.append(url) or _MEDIA
    try:
        player = {"url": "https://host.test/x/master.m3u8", "key": key, "master": _MASTER}
        files = reanime_api.readable_playlists(player, dub=True)
    finally:
        reanime_api._fetch_playlist = original
    assert sorted(fetched) == ["https://host.test/x/a/english.m3u8", "https://host.test/x/a/video.m3u8"]
    assert "jpn" not in files["master.m3u8"] and 'DEFAULT=YES,URI="0.m3u8"' in files["master.m3u8"]
    assert "\n1.m3u8\n" in files["master.m3u8"]
    assert 'URI="https://host.test/x/a/key.bin"' in files["1.m3u8"]
    assert "\nhttps://cdn.test/seg-0.png\n" in files["1.m3u8"]
    assert "\nhttps://host.test/x/a/seg-1.png\n" in files["1.m3u8"]


def test_subtitles():
    for name in ("xbmcgui", "xbmcvfs"):
        sys.modules.setdefault(name, mock.MagicMock())
    from providerModules.a4kEmbeds.listitem import _subtitle_filename
    from providers.a4kEmbeds.en.adaptive.reanime import _pick_subtitles

    labels = [
        "Arabic (Saudi Arabia)",
        "English (Signs & Songs)",
        "English (Dubtitle(AI))",
        "English (Full Subs (Official Subs))",
        "French (Track 10 (FRE))",
    ]
    tracks = [{"label": label, "format": "ass"} for label in labels]
    tracks.append({"label": "English (English)", "format": "sup"})
    used = set()
    assert [_subtitle_filename(track, "ass", used) for track in _pick_subtitles(tracks, dub=False)] == [
        "Full Subs (Official Subs).eng.ass",
        "Dubtitle(AI).eng.ass",
        "Signs & Songs.eng.ass",
        "Saudi Arabia.ara.ass",
        "French.fre.ass",
    ]
    assert _subtitle_filename({"label": "English (Signs & Songs)"}, "ass", used) == "Signs & Songs 2.eng.ass"
    assert [track["label"] for track in _pick_subtitles(tracks, dub=True)] == ["English (Signs & Songs)"]


def test_saved_subtitles_stay_in_place():
    from providerModules.a4kEmbeds import listitem

    with tempfile.TemporaryDirectory() as folder, mock.patch.object(listitem, "xbmcvfs") as vfs:
        vfs.translatePath.return_value = folder
        listitem._save_subtitles([("old.eng.srt", b"1"), ("same.eng.srt", b"2")])
        same = os.path.join(folder, "same.eng.srt")
        os.utime(same, (1, 1))
        paths = listitem._save_subtitles([("same.eng.srt", b"2"), ("new.eng.srt", b"3")])
        assert sorted(os.listdir(folder)) == ["new.eng.srt", "same.eng.srt"]
        assert os.path.getmtime(same) == 1, "an unchanged file must not be rewritten"
        assert paths == [listitem._SUBTITLE_DIR + "same.eng.srt", listitem._SUBTITLE_DIR + "new.eng.srt"]


def test_subtitle_shift():
    from providerModules.a4kEmbeds.hls_time import first_timestamp, shift_subtitles

    ass = b"Dialogue: 0,0:59:59.60,1:00:01.00,Default,,0,0,0,,At 0:00:01.00, hi\r\n"
    moved = shift_subtitles(ass, 1.483)
    assert moved == b"Dialogue: 0,1:00:01.08,1:00:02.48,Default,,0,0,0,,At 0:00:01.00, hi\r\n", moved
    assert shift_subtitles(b"1\n00:00:05,360 --> 00:00:59,900\nHi\n", 0.2) == b"1\n00:00:05,560 --> 00:01:00,100\nHi\n"
    assert shift_subtitles(ass, 0) is ass

    ticks = int(1.483 * 90000)
    stamp = bytes(
        [0x21 | ticks >> 29 & 0x0E, ticks >> 22 & 0xFF, ticks >> 14 & 0xFE | 1, ticks >> 7 & 0xFF, ticks << 1 & 0xFE | 1]
    )
    packet = (b"\x47\x41\x00\x10" + b"\0\0\1\xe0\0\0\x80\x80\x05" + stamp).ljust(188, b"\xff")
    assert abs(first_timestamp(b"\x47\x40\x00\x10".ljust(188, b"\xff") + packet) - 1.483) < 0.001
    assert first_timestamp(b"not a video" * 40) is None


if __name__ == "__main__":
    test_subtitle_shift()
    test_saved_subtitles_stay_in_place()
    test_subtitles()
    test_key_mixer()
    test_playlists()
    print("ok")
