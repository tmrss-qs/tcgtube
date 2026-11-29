# TCGTube — Build Log

Running log of how this gets built, kept live for the accompanying essay. Numbers here are measured, not vibes.

## 2026-11-02 — Day 0: idea, probes, scaffolding

**Origin.** Karpathy's HackerTube tweet (Hack 43M HN comments → 6,454 videos people keep recommending → clean static site, ~2h with Opus 5.5). We're applying the same pattern to two corpora Tom actually cares about: TCG content and product management content.

**Probes (real numbers):**

- Arctic Shift interactive API: works but flaky under load — unquoted body searches 422 ("Timeout. Maybe slow down"), quoted-phrase searches succeeded once then started timing out. **Decision:** the mining pipeline uses the monthly dump files / parquet mirror, not the interactive API.
- HN (Algolia) as a PM corpus: `"product management" + youtube` = **71 comments ever**; `"product manager" + youtube` = **144 ever**. HN is dev-heavy; PM video recs live on Reddit. **Decision:** PM corpus = r/ProductManagement + friends, not HN.
- Karpathy's site exposes his full dataset at `/api/list` (30 per page, `offset` paging). Pulled all **6,454 videos** in 215 requests (~13MB). Content types: talk 1,448 / explainer 1,091 / demo 827 / comedy 567 / commentary 457 / documentary 404 / interview 342 / lecture 317…
- Cross-check of his set against our corpora: only **22 PM-relevant** and **47 TCG/game-adjacent** videos. Confirms both corpora need their own mining; his data is the schema blueprint, not seed content.
- Schema worth stealing wholesale: per-video `summary`, `why_hn` (the human-reason it keeps being recommended), `content_type`, `level`, `shelf_life`, `primary_topic`, `tags`, `score`/`whys` (vouch count).

**Product decisions:**

- One engine, two corpora (TCG first, PM second — second should be a config change, not a rebuild).
- Hosting: existing Cloudflare setup, subdomains `tcg.tmrss.co` / `pm.tmrss.co`. Free, push-to-deploy. A standalone domain can come later without rebuilding. *(Superseded same evening — see Naming below: one domain, vault.tmrss.co.)*
- Each corpus publishes an **RSS feed** (weekly digest of newly-vouched videos) — subscribe in Readwise Reader. Push distribution for a static site, zero ongoing cost.
- Filters: by game/topic, by content type (learning / gameplay / openings), minimum vouch count, no Shorts (<60s via API duration).
- Openings will be the thinnest category by construction — Redditors rarely vouch for opening videos. The ones they do vouch for are the legends. That's fine; it's a feature of "human vouches" as a signal, not a bug.

**Infra decisions:**

- Public repo from day one (github.com/tmrss-qs/tcgtube), MIT, no keys in the repo — YouTube API key via `.env`.
- Build on the Mac mini (M4, 24GB). Watch disk: full Arctic Shift monthly dumps are 50GB+ each — use per-subreddit files / parquet queries, not whole-month downloads.

**Naming (evolved over one evening, kept for the record):** repo briefly `vouchtube` (the signal is human *vouches*), renamed to **tcgtube** on Tom's call — name each thing after what it is. Umbrella product = **The Vault** at `vault.tmrss.co`: one domain, hub page, `/tcg` and `/pm` sections with per-section RSS. Two subdomains died in favor of one door each.

**Design (settled 2 Nov, after sketch rounds):** five variants were sketched (~/.hermes/workspace/tcgtube/sketches/): three invented takes (noir / quiet index / tool dense) — Tom's verdict: "too AI generated UI wise, bit ugly." Lesson recorded: don't invent UI; copy real systems. Rebuilt as two faithful copies — 004-youtube-calm (Karpathy's actual HackerTube CSS: white/#0f0f0f/#ff6600) and 005-macwright-vault (macwright.com's real tokens, Tom's chosen lineage for tmrss.co). Tom's call: **hybrid — layout of 004, color/style of 005.** = 006-hybrid: sticky header, filter text-links (active = madder red #B44240 box), 4-col thumbnail grid, serif underlined titles (red on hover), serif why-blurbs, mono metadata with red vouch counts, square corners, zero shadows/pills/rounded cards. THE target look.

**Next:** stand up the TCG mining against the Reddit dumps → first real vouch counts → then enrichment + site.

## 2026-11-29 — The pivot: four shelves instead of six content types

**Why.** Tom's call: categorise around what viewers come for — *learn the game*, *pack openings*, *real-life play* — instead of the v1 keyword types (learning / gameplay / review / talk / commentary / other), where "other" swallowed ~60%.

**What the data said first (keyword pass over 14,221 videos):** Learn ~1,425, Play ~2,620, Openings ~365 (top vouch count **16**), unbucketable ~8,400. Two lessons: Reddit almost never vouches for openings, and the best-loved videos (Rhystic Studies essays, Topdeck of the Century, Numberphile on shuffling) fit none of the three. Tom's decisions: add a 4th shelf, **Culture & stories**; fill Openings from a second source ranked by YouTube engagement; **Real-life play = paper only**.

**classify.py (new).** LLM labels via a free Nous Portal model (`upstage/solar-mini4:free`, cost $0), 40 videos/batch, 4–6 parallel workers, resumable. 14,221 Reddit videos labelled in ~10 min: culture 5,026 / learn 4,821 / play 2,664 / drop 1,363 / openings 347. Prompt lesson: listing more "drop" reasons made the small model over-drop — it threw out 7,953 of 10,130 legit openings. Fix = a separate, simpler keep/drop prompt for the openings source (31/40 of a wrongly-dropped sample came back as keep).

**openings.py (new).** 36 YouTube searches (18 queries × medium/long, order=viewCount) across MTG, Pokémon, Yu-Gi-Oh, Lorcana, FAB, Riftbound, One Piece, Digimon → 251 channels seen, **134 "opening channels"** (≥2 opening hits) → walked their last ~500 uploads → 16,763 opening-titled IDs → **10,130** with ≥5k views, not Shorts. Score = like rate × log10(views). This is also the first source with **Riftbound and 2026** content — the Reddit torrent stops Dec 2025.

**Ranking hygiene learned the hard way:** one channel (ShortPocketMonster) took ~15 of the top 20 → per-channel cap (25) + 0.8× decay per further video. Giveaways game the like rate ("WIN A BOX FREE" ranked #1) → title filter. LLM game labels drift inside batches (Mystic Rips → MTG) → title keywords first, then the channel's usual game, then the subreddit it was vouched in, LLM last. "The Command Zone 151" is not Pokémon 151.

**Result (build 29 Nov):** 14,575 videos — Learn 4,821 · Pack openings 1,975 (95 Riftbound) · Real-life play 2,589 · Culture & stories 5,190. Tabs replace the type chips; game chips per tab; quote blurbs stripped of URLs; hub page = four doors. Not deployed yet.
