* [v0.4.3]:
  * Prism can update a4kEmbeds by itself from this version on
  * Added Re:ANIME (reanime.cz): anime series and films, SUB / DUB, 1080p, with subtitles
  * Anikoto / Re:ANIME: subtitle tracks show their real name instead of `TemporarySubs`
  * Anikoto / Re:ANIME: subtitles are in sync when the stream does not start at zero (they were 1.5 seconds early)
  * Watchnixtoons2: 2-3x faster lookup through the site's own show lists, finds shows its search missed
  * Watchnixtoons2: only the exact show is matched (no more lookalike shows or wrong seasons)
  * Watchnixtoons2: finds old cartoons numbered like `Episode 503` (season 5, episode 3)
  * Watchnixtoons2: uses the free player when the page also has a Premium one, hides Premium-only episodes
  * Watchnixtoons2: retries when the site rate-limits instead of reporting no sources
  * Cinejoy: works again on the new site (cinejoy.pk), checks all servers at once, real quality labels (up to 4K)
  * Cinejoy: use Simkl's TMDB season and episode numbers (Frieren S2E1 is TMDB S1E29)
  * Watchnixtoons2: uses matching TVDB numbers for anime seasons, no wrong episodes for specials
  * Anikoto: faster lookup, real quality labels, and SUB / DUB are listed only when they exist
  * Anikoto: fixed anime with separate audio tracks playing without sound
  * Removed Movy: the site moved to movy.sc and its API now refuses requests from outside its own page

* [v0.4.2]:
  * Fixed Anikoto / MegaPlay playback after API changes (encrypted `enc` responses)
  * MegaPlay resolver decrypts stream URLs, passes `s=tcdn`, and builds tokenized HLS variant URLs
  * Anikoto referer set to anikototv.to (primary mirror); MAL fallback embeds include `s=tcdn`

* [v0.4.1]:
  * Added Cinejoy adaptive provider (TMDB movies / TV, multi-server HLS)
  * Added Movy adaptive provider (TMDB movies / TV, encrypted API)
  * Cinejoy seal: pure-Python crypto (no WASM runtime in the pack)

* [v0.4.0]:
  * Added adaptive scrapers (Anikoto, Watchnixtoons2)
