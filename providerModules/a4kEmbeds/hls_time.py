# -*- coding: utf-8 -*-
"""Lines external subtitles up with HLS video.

Many HLS streams start at 1.48 s instead of 0. Kodi compares subtitles with that raw clock,
so without a shift every line shows too early.
"""

from __future__ import annotations

import re
import urllib.parse

from providerModules.a4kEmbeds import request as http
from providerModules.a4kEmbeds.core import tools
from providerModules.a4kEmbeds.crypto.pyaes.aes import AESModeOfOperationCBC

_PACKET = 188
_HEAD_BYTES = 16384
_ASS_LINE = re.compile(rb"(?m)^(Dialogue: *[^,\r\n]*,)(\d+:\d\d:\d\d\.\d\d),(\d+:\d\d:\d\d\.\d\d)")
_SRT_LINE = re.compile(rb"(\d\d:\d\d:\d\d[,.]\d{3})( *--> *)(\d\d:\d\d:\d\d[,.]\d{3})")


def first_timestamp(data):
    """Seconds of the first video frame in MPEG-TS data, else None."""
    for start in range(0, len(data) - _PACKET + 1, _PACKET):
        packet = data[start : start + _PACKET]
        if packet[0] != 0x47:
            return None
        if not packet[1] & 0x40:
            continue
        offset = 4 + (packet[4] + 1 if packet[3] & 0x20 else 0)
        pes = packet[offset : offset + 14]
        if len(pes) == 14 and pes[:3] == b"\0\0\1" and 0xE0 <= pes[3] <= 0xEF and pes[7] & 0x80:
            ticks = (pes[9] >> 1 & 7) << 30 | pes[10] << 22 | pes[11] >> 1 << 15 | pes[12] << 7 | pes[13] >> 1
            return ticks / 90000.0
    return None


def start_time(playlist, url, headers):
    """Seconds at which the stream's clock starts; 0 when it cannot be read."""
    try:
        if "#EXT-X-STREAM-INF" in playlist:
            url = urllib.parse.urljoin(url, _links(playlist)[0])
            playlist = http.get(url, headers=headers, timeout=10).text
        segment = urllib.parse.urljoin(url, _links(playlist)[0])
        head = dict(headers or {}, Range=f"bytes=0-{_HEAD_BYTES - 1}")
        data = http.get(segment, headers=head, timeout=10).content[:_HEAD_BYTES]
        key = re.search(r'#EXT-X-KEY:METHOD=AES-128,URI="([^"]+)"(?:,IV=0x([0-9a-fA-F]{32}))?', playlist)
        if key:
            secret = http.get(urllib.parse.urljoin(url, key.group(1)), headers=headers, timeout=10).content
            number = re.search(r"#EXT-X-MEDIA-SEQUENCE:(\d+)", playlist)
            sequence = int(number.group(1)) if number else 0
            aes = AESModeOfOperationCBC(
                secret, bytes.fromhex(key.group(2)) if key.group(2) else sequence.to_bytes(16, "big")
            )
            data = b"".join(aes.decrypt(data[i : i + 16]) for i in range(0, len(data) // 16 * 16, 16))
        seconds = first_timestamp(data) or 0.0
    except Exception as exc:
        tools.log(f"subtitles: stream start time unknown ({exc})", "info")
        return 0.0
    tools.log(f"subtitles: stream starts at {seconds:.2f}s", "debug")
    return seconds


def _links(playlist):
    return [line.strip() for line in playlist.splitlines() if line.strip() and not line.startswith("#")]


def shift_subtitles(content, seconds):
    """Move every ASS/SRT/VTT line in ``content`` (bytes) later by ``seconds``."""
    if not seconds:
        return content

    def moved(stamp):
        text = stamp.decode("ascii").replace(",", ".")
        hours, minutes, rest = text.split(":")
        digits = len(rest) - 3
        unit = 10 ** digits
        total = round((int(hours) * 3600 + int(minutes) * 60 + float(rest) + seconds) * unit)
        whole, fraction = divmod(total, unit)
        separator = "," if b"," in stamp else "."
        hour = str(whole // 3600).zfill(len(hours))
        return f"{hour}:{whole // 60 % 60:02d}:{whole % 60:02d}{separator}{fraction:0{digits}d}".encode("ascii")

    content = _ASS_LINE.sub(lambda m: m.group(1) + moved(m.group(2)) + b"," + moved(m.group(3)), content)
    return _SRT_LINE.sub(lambda m: moved(m.group(1)) + m.group(2) + moved(m.group(3)), content)
