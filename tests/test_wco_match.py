# Offline check of WCO show/episode matching. Run from the repo root (needs requests):
#   python -m tests.test_wco_match
from providerModules.a4kEmbeds.core import tmdb_numbers
from providerModules.a4kEmbeds.wco_api import _get_series_variants, _parse_show_list, find_episode_match


def series(*titles):
    return [{"title": title, "url": title} for title in titles]


def shows(results, titles, year=None):
    return [row["title"] for row in _get_series_variants(series(*results), titles, year)]


def best(titles, season, episode, is_anime=False, absolute=None):
    rows = find_episode_match([{"title": title} for title in titles], season, episode, is_anime, absolute)
    return rows[0]["title"] if rows else None


# Only the exact show, never a lookalike.
assert shows(["Death Note", "Death Note (2015)", "Astro Note"], ["Death Note"], "2006") == ["Death Note"]
assert shows(["Death Note", "Death Note (2015)"], ["Death Note"], "2015") == ["Death Note (2015)"]
assert shows(["Fortnite x The Simpsons", "The Simpsons"], ["The Simpsons"]) == ["The Simpsons"]
assert shows(["Naruto English Subbed", "Naruto English Dubbed"], ["Naruto"]) == [
    "Naruto English Subbed",
    "Naruto English Dubbed",
]
assert shows(["Dragon Ball Z"], ["Dragon Ball"]) == []

# The site's show list: the 2016 reboot has its year only in the link.
listed = _parse_show_list(
    '<ul id="anime-search"><li data-id="1"><a href="/anime/ben-10">Ben 10</a></li>\n'
    '<li><a href="/anime/ben-10-2016?season=all&lang=sub" title="x">Ben 10 Reboot</a></li></ul><div class="bartitle">'
)
assert [row["title"] for row in _get_series_variants(listed, ["Ben 10"], "2016")] == ["Ben 10 Reboot"]
assert [row["title"] for row in _get_series_variants(listed, ["Ben 10"], "2005")] == ["Ben 10"]
assert listed[1]["url"].endswith("/anime/ben-10-2016")
assert _parse_show_list("<html>blocked</html>") == []

# Old cartoons: "Episode 503" is season 5 episode 3.
simpsons = ["Season 6 Episode 3 Another Clip Show", "Episode 503 Homer Goes to College", "Episode 103 Homer's Odyssey"]
assert best(simpsons, 5, 3) == simpsons[1]
assert best(simpsons, 6, 3) == simpsons[0]
assert best(simpsons, 7, 3) is None

# Unseasoned episodes are season 1 when the page also has seasons.
ben10 = ["Season 2 Episode 3 - The Big Tick", "Episode 3 The Krakken", "Season 3 Episode 5 - 3 Wishes"]
assert best(ben10, 1, 3) == ben10[1]
assert best(ben10, 2, 3) == ben10[0]
assert best(ben10, 4, 3) is None

# An anime page numbered straight through keeps working for later seasons.
assert best(["Episode 1100 English Subbed"], 21, 1100, is_anime=True) == "Episode 1100 English Subbed"

assert best(["Episode 1100.5 English Dubbed"], 21, 1100, is_anime=True) is None

# Frieren S2E1 on a page numbered straight through is episode 29, never episode 1.
straight = ["Episode 29 English Subbed", "Episode 1 English Subbed"]
assert best(straight, 2, 1, is_anime=True, absolute=29) == straight[0]
assert best(straight[1:], 2, 1, is_anime=True, absolute=29) is None
assert best(["Season 2 Episode 1 English Subbed"] + straight, 2, 1, is_anime=True, absolute=29).startswith("Season 2")
assert best(["Episode 3"], 0, 3) is None  # specials

assert best(["Season 12 Episode 13-14 Birthday Blowout"], 12, 14)  # double episode

# TMDB sites get Simkl's TMDB pair, and TVDB's only when there is none.
frieren = {"tmdb_season": "1", "tmdb_episode": "29", "tvdb_season_number": "2", "tvdb_episode_number": "1"}
assert tmdb_numbers(frieren) == (1, 29)
assert tmdb_numbers({"tvdb_season_number": "2", "tvdb_episode_number": "1", "tmdb_season": ""}) == (2, 1)

print("ok")
