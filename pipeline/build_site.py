#!/usr/bin/env python3
"""Build The Vault static site from enriched data.

Input:  data/enriched.json
Output: site/index.html         (hub)
        site/tcg/index.html     (TCG grid, client-side filters)
        site/tcg/data.js        (embedded video records)
        site/tcg/rss.xml        (weekly-style digest feed)

Design: 006-hybrid — grid layout of the youtube-calm sketch, color/style of
the macwright sketch (#B44240 accent, serif underlined titles, mono meta).
Buckets + games come from classify.py (LLM labels, data/labels.json); the
Openings tab also pulls in openings.py's YouTube-engagement source.
"""
import html
import json
import os
import re
import datetime
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
OUT = os.path.join(ROOT, "site")

# Joke links that aren't real vouches (rickroll etc.)
DENY = {"dQw4w9WgXcQ"}
# Hand corrections where the classifier is confidently wrong on a high-ranked video
OVERRIDE = {
    "AGXG5rNe_tI": "culture",  # LSV Breaks MTGO — a beloved digital bug clip, not paper play
}
DIGITAL = re.compile(r"\bmtgo\b|\barena\b|mtga|\bptcgo\b|tcg live|master duel|duel links|cockatrice|untap\.in|xmage|spellslingers", re.I)
COMEDY_CHANNELS = {"ProZD"}
BUCKETS = [  # (key, tab label, one-line description) — Tom's pivot, 29 Nov 2026
    ("learn", "Learn the game", "How to play, rules, deckbuilding and strategy — the videos people point newcomers to."),
    ("openings", "Pack openings", "Booster boxes, collector boxes and breaks, ranked by how much viewers actually liked them."),
    ("play", "Real-life play", "Paper Magic and friends: tournament coverage, feature matches and games at the table."),
    ("culture", "Culture & stories", "Essays, lore, history, comedy and the moments the community never stopped talking about."),
]
GAME_ORDER = ["MTG", "Pokemon", "Yu-Gi-Oh", "Lorcana", "FAB", "Riftbound", "One Piece", "Digimon", "Other TCG", "General"]
# YouTube-ranked openings: giveaways and announcements game the like rate; streams run for hours
NOT_OPENING = re.compile(r"pack with me|packing|giveaway|\bwin\b|\bfree\b|announce|\bstream|\blive\b|contest|blind box|\bmini\b|sports|baseball|football|basketball", re.I)
MAX_OPENING_S = 90 * 60
MAX_PER_CHANNEL = 25
CHANNEL_DECAY = 0.8  # each further video from the same channel ranks at 0.8x
NON_ENGLISH = re.compile(r"\b(caja|cartas|sobres|abriendo|abr[ií]|episodio|puedo|dejarlo|cuando|quiera|colecci[oó]n|de la|del|mi primer|cofres|abrindo|pacotes|ouvrir|ouverture|carte|booster öffnen|auspacken|apriamo|voglio|il regno|per la prima|menos|humilde|mi unboxing|sobre|bustine|apertura)\b", re.I)
GAME_KEYWORDS = [  # title keywords beat the LLM's game guess (it drifts inside batches)
    ("Pokemon", re.compile(r"pok[eé]mon|pikachu|charizard|\betb\b|elite trainer|pok[eé]mon 151|evolving skies|surging sparks|prismatic|scarlet|violet|sword ?& ?shield|paldea|obsidian flames|paradox rift|darkness ablaze|rebel clash|crown zenith|chilling reign|fusion strike|vivid voltage|lost origin|silver tempest|hidden fates|cosmic eclipse|team up|unified minds|burning shadows|base set|team rocket|neo genesis|destined rivals|journey together|mega evolution|stellar crown|twilight masquerade|temporal forces|shrouded fable|black bolt|white flare|phantasmal|ascended heroes|chaos rising", re.I)),
    ("MTG", re.compile(r"\bmtg\b|magic:? the gathering|collector booster|set booster|draft booster|play booster|secret lair|commander|\bfat ?pack|modern horizons|foundations|duskmourn|bloomburrow|outlaws|thunder junction|karlov|ixalan|eldraine|lord of the rings|final fantasy|doctor who|warhammer|fallout|dominaria|ravnica|innistrad|zendikar|kaldheim|strixhaven|kamigawa|theros|amonkhet|kaladesh|alpha|beta|unlimited|revised|tarkir|aetherdrift|edge of eternities|spider-?man|avatar|lorwyn|shadowmoor|battlebond|masters", re.I)),
    ("Yu-Gi-Oh", re.compile(r"yu-?gi-?oh|\bygo\b|duelist|quarter century|legendary collection|rarity collection|maze of|dark revelation|blue-?eyes|exodia|metal raiders|legend of blue", re.I)),
    ("Lorcana", re.compile(r"lorcana|enchanted|illumineer|first chapter|rise of the floodborn|ursula|shimmering skies|azurite sea", re.I)),
    ("Riftbound", re.compile(r"riftbound|origins proving|spiritforged|unleashed|vendetta|radiance|league of legends tcg", re.I)),
    ("One Piece", re.compile(r"one piece|\bop-?\d{2}\b|\beb-?\d{2}\b|romance dawn|paramount war", re.I)),
    ("Digimon", re.compile(r"digimon|\bbt-?\d{1,2}\b", re.I)),
    ("FAB", re.compile(r"flesh and blood|flesh & blood|\bfab\b|uprising|monarch|tales of aria|everfest|heavy hitters|part the mistveil|rosetta", re.I)),
]


SUB_GAME = {"magicTCG": "MTG", "EDH": "MTG", "CompetitiveEDH": "MTG", "mtgfinance": "MTG",
            "yugioh": "Yu-Gi-Oh", "PokemonTCG": "Pokemon", "FleshandBloodTCG": "FAB", "Lorcana": "Lorcana"}


def sub_game(subs):
    """The game a video was vouched in, when all its vouching subreddits agree."""
    games = {SUB_GAME[s] for s in subs if s in SUB_GAME}
    return games.pop() if len(games) == 1 else None


def clean_why(t):
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t or "")      # markdown links -> text
    t = re.sub(r"\S*(https?://|www\.|youtu\.?be)\S*", "", t)       # bare URLs
    t = re.sub(r"[*_>#`]+|&gt;|&amp;", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -:|,")
    return t if len(t) >= 12 else ""


def title_game(title):
    for g, rx in GAME_KEYWORDS:
        if rx.search(title):
            return g
    return None
MIN_OPENING_VIEWS = 10000
OPENING_TITLE = re.compile(r"\bopen(ing|s|ed)?\b|unbox|break|booster|collector|\bETB\b|elite trainer|\bpacks?\b|pulls?\b|cracking|bundle|secret lair", re.I)


def load_records():
    """Reddit-vouched records + YouTube-ranked openings, labelled by classify.py."""
    with open(os.path.join(ROOT, "data", "enriched.json")) as fh:
        recs = [dict(r, source="reddit") for r in json.load(fh)]
    op = os.path.join(ROOT, "data", "openings.json")
    if os.path.exists(op):
        with open(op) as fh:
            recs += json.load(fh)
    with open(os.path.join(ROOT, "data", "labels.json")) as fh:
        labels = json.load(fh)
    olp = os.path.join(ROOT, "data", "labels_openings.json")
    olabels = json.load(open(olp)) if os.path.exists(olp) else {}
    per_channel = {}
    out, seen = [], set()
    for r in recs:
        vid = r["video_id"]
        if vid in DENY or vid in seen:
            continue
        lab = labels.get(vid)
        if r["source"] == "youtube":
            # came from the openings pipeline: openings unless the classifier says it's junk
            ol = olabels.get(vid)
            bucket = "openings" if ol and ol["keep"] and not NOT_OPENING.search(r["title"]) \
                and not NON_ENGLISH.search(r["title"]) \
                and r["duration_s"] <= MAX_OPENING_S and r["views"] >= MIN_OPENING_VIEWS else "drop"
            game = title_game(r["title"]) or "?" + (ol["game"] if ol else "Other TCG")
        else:
            if not lab:
                continue
            bucket = lab["bucket"]
            game = title_game(f"{r['title']} {r['channel']}") or sub_game(r["subreddits"]) or lab["game"]
            if bucket == "play" and (DIGITAL.search(r["title"]) or r["channel"] in COMEDY_CHANNELS):
                bucket = "culture"  # Tom's rule: Real-life play is paper only
            bucket = OVERRIDE.get(vid, bucket)
            if bucket == "openings" and not OPENING_TITLE.search(r["title"]):
                bucket = "culture"  # retailer promos, trailers etc. the classifier filed as openings
        if bucket == "drop":
            continue
        seen.add(vid)
        r["bucket"], r["game"] = bucket, game
        r["why"] = clean_why(r.get("why"))
        out.append(r)
    return out


def rss(entries, out_path):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    items = []
    for r in entries[:50]:
        link = f"https://www.youtube.com/watch?v={r['video_id']}"
        items.append(
            f"    <item>\n"
            f"      <title>{html.escape(r['title'])}</title>\n"
            f"      <link>{link}</link>\n"
            f"      <guid isPermaLink=\"false\">vault-{r['video_id']}</guid>\n"
            f"      <description>{html.escape(r['why'][:280])}</description>\n"
            f"      <pubDate>{now}</pubDate>\n"
            f"    </item>")
    doc = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>The Vault — TCG</title>
    <link>https://vault.tmrss.co/tcg</link>
    <description>Videos the TCG community actually vouches for. No algorithm, no Shorts.</description>
    <lastBuildDate>{now}</lastBuildDate>
{chr(10).join(items)}
  </channel>
</rss>
"""
    with open(out_path, "w") as fh:
        fh.write(doc)


def main():
    recs = load_records()
    # vouched first (by vouch count); YouTube-ranked openings sort by engagement
    recs.sort(key=lambda r: (-r.get("vouchers", 0), -r.get("engagement", 0)))
    # games for openings whose title had no keyword: the channel's usual game, else the LLM guess
    yt = [r for r in recs if r["source"] == "youtube"]
    ch_games = {}
    for r in yt:
        if not r["game"].startswith("?"):
            ch_games.setdefault(r["channel"], Counter())[r["game"]] += 1
    for r in yt:
        if r["game"].startswith("?"):
            c = ch_games.get(r["channel"])
            r["game"] = c.most_common(1)[0][0] if c else r["game"][1:]
    # one channel can't own the Openings tab: cap per channel, and decay each further video's rank
    yt.sort(key=lambda r: -r["engagement"])
    seen_ch, capped = {}, set()
    for r in yt:
        k = seen_ch.get(r["channel"], 0)
        seen_ch[r["channel"]] = k + 1
        r["engagement"] = round(r["engagement"] * CHANNEL_DECAY ** k, 3)
        if k >= MAX_PER_CHANNEL:
            capped.add(r["video_id"])
    recs = [r for r in recs if r["video_id"] not in capped]
    games = [g for g in GAME_ORDER if any(r["game"] == g for r in recs)]
    os.makedirs(os.path.join(OUT, "tcg"), exist_ok=True)
    keep = ("video_id", "title", "channel", "duration_s", "views", "vouchers", "published",
            "why", "game", "bucket", "source", "likes", "engagement")
    slim = [{k: r[k] for k in keep if k in r} for r in recs]
    with open(os.path.join(OUT, "tcg", "data.js"), "w") as fh:
        fh.write("const DATA = " + json.dumps(slim, ensure_ascii=False) + ";\n")
    counts = {b: sum(1 for r in recs if r["bucket"] == b) for b, _, _ in BUCKETS}

    # TCG page (006-hybrid)
    page = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>The Vault — TCG</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{--mono:"Berkeley Mono","JetBrains Mono","SF Mono",Monaco,Consolas,monospace;--sans:-apple-system,BlinkMacSystemFont,"avenir next",avenir,helvetica,arial,sans-serif;--serif:Georgia,serif;--bg:#fff;--text:#111;--dim:#555;--accent:#B44240;--line:#eee}
body{background:var(--bg);color:var(--text);font-family:var(--sans);line-height:1.5;font-size:16px;-webkit-font-smoothing:antialiased}
.top{border-bottom:2px solid var(--text);padding:26px 0 14px;position:sticky;top:0;background:var(--bg);z-index:5}
.topin{max-width:1096px;margin:0 auto;padding:0 24px;display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:8px}
.brand{font-weight:700;font-size:22px}
.brand small{font-family:var(--serif);color:var(--dim);font-weight:400;font-size:.85rem;margin-left:12px}
nav a{color:var(--text);text-decoration:underline;text-decoration-skip-ink:auto;font-size:.9rem;margin-left:16px}
nav a.on{font-weight:700}
.main{max-width:1096px;margin:0 auto;padding:14px 24px 70px}
.filters{margin:10px 0 4px;font-size:.9rem}
.filters a{color:var(--text);text-decoration:underline;text-decoration-skip-ink:auto;margin-right:13px;cursor:pointer}
.filters a.on{font-weight:700;text-decoration:none;background:var(--accent);color:#fff;padding:1px 6px}
.tabs{display:flex;gap:0;border-bottom:1px solid var(--text);margin-top:18px;flex-wrap:wrap}
.tabs a{font-family:var(--serif);font-size:1.1rem;padding:8px 16px 7px;color:var(--text);text-decoration:none;cursor:pointer;border:1px solid transparent;border-bottom:none;margin-bottom:-1px}
.tabs a:hover{text-decoration:underline}
.tabs a.on{border-color:var(--text);background:var(--bg);font-weight:700}
.tabs a span{font-family:var(--mono);font-size:.7rem;color:var(--dim);margin-left:6px;font-weight:400}
.blurb{font-family:var(--serif);color:var(--dim);margin:16px 0 2px;font-size:.98rem}
.count{font-family:var(--mono);font-size:.75rem;color:var(--dim);margin:10px 0 22px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(236px,1fr));gap:30px 20px}
.v{cursor:pointer}
.thumb{position:relative;aspect-ratio:16/9;border:1px solid var(--line)}
.thumb img{width:100%;height:100%;object-fit:cover;display:block;background:var(--line)}
.dur{position:absolute;right:5px;bottom:5px;background:rgba(17,17,17,.85);color:#fff;font-family:var(--mono);font-size:.68rem;padding:1px 5px}
.t{color:var(--text);font-family:var(--serif);font-size:1.02rem;line-height:1.35;margin-top:10px;text-decoration:underline;text-decoration-skip-ink:auto;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.v:hover .t{background:var(--accent);color:#fff}
.why{font-family:var(--serif);font-size:.86rem;color:var(--dim);margin-top:5px;line-height:1.45;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.m{font-family:var(--mono);font-size:.72rem;color:var(--dim);margin-top:7px}
.m b{color:var(--accent);font-weight:400}
.foot{margin-top:52px;font-family:var(--mono);font-size:.75rem;color:var(--dim);border-top:1px solid var(--line);padding-top:14px}
@media(max-width:640px){.main{padding:10px 14px 60px}.topin{padding:0 14px}.grid{grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:22px 12px}}
</style></head><body>
<div class="top"><div class="topin"><div class="brand">The Vault <small>videos people actually vouch for — no algorithm, no Shorts</small></div><nav><a class="on" href="/tcg/">TCG</a><a href="/tcg/rss.xml">RSS</a></nav></div></div>
<div class="main">
<div class="tabs" id="tabs"></div>
<div class="blurb" id="blurb"></div>
<div class="filters" id="chips"></div>
<div class="count" id="meta"></div>
<div class="grid" id="grid"></div>
<div class="foot">The Vault — Learn, Play and Culture are community-vouched: mined from 20 years of Reddit (2005–2025), ranked by how many different people recommended each video. Pack openings are rarely vouched for on Reddit, so that tab is ranked by YouTube engagement (like rate × reach) across __OPENCH__ opening channels. vault.tmrss.co</div>
</div>
<script src="data.js?v=__BUILD__"></script>
<script>
const BUCKETS=__BUCKETS__,GAMES=__GAMES__;
let tab=(location.hash||'#learn').slice(1),actG=new Set();
if(!BUCKETS.some(b=>b[0]===tab))tab='learn';
const tabs=document.getElementById('tabs'),blurb=document.getElementById('blurb'),chips=document.getElementById('chips'),grid=document.getElementById('grid'),meta=document.getElementById('meta');
function mk(label,on,fn){const b=document.createElement('a');b.className=on?'on':'';b.innerHTML=label;b.onclick=()=>{fn();render()};return b}
function fmt(n){return n>=1e6?(n/1e6).toFixed(1)+'M':n>=1e3?Math.round(n/1e3)+'k':String(n)}
function esc(t){return String(t||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
window.onhashchange=()=>{const h=location.hash.slice(1);if(BUCKETS.some(b=>b[0]===h)){tab=h;actG.clear();render()}};
function render(){
 const inTab=DATA.filter(c=>c.bucket===tab);
 tabs.innerHTML='';
 BUCKETS.forEach(b=>tabs.appendChild(mk(b[1]+'<span>'+DATA.filter(c=>c.bucket===b[0]).length.toLocaleString()+'</span>',tab===b[0],()=>{tab=b[0];actG.clear();history.replaceState(null,'','#'+b[0])})));
 blurb.textContent=BUCKETS.find(b=>b[0]===tab)[2];
 chips.innerHTML='';
 chips.appendChild(mk('every game',actG.size===0,()=>{actG.clear()}));
 GAMES.filter(g=>inTab.some(c=>c.game===g)).forEach(g=>chips.appendChild(mk(g,actG.has(g),()=>{actG.has(g)?actG.delete(g):actG.add(g)})));
 let rows=inTab.filter(c=>actG.size===0||actG.has(c.game));
 const yt=tab==='openings';
 if(yt)rows=rows.slice().sort((a,b)=>(b.engagement||0)-(a.engagement||0)||b.vouchers-a.vouchers);
 meta.textContent=rows.length.toLocaleString()+' videos · '+(yt?'ranked by engagement (like rate × reach), vouched picks included':'ranked by Reddit vouches')+' · Shorts excluded';
 grid.innerHTML=rows.slice(0,600).map(c=>{const m=Math.floor(c.duration_s/60),s=String(c.duration_s%60).padStart(2,'0');
  const signal=c.source==='youtube'?`<b>${fmt(c.views)} views · ${(100*c.likes/c.views).toFixed(1)}% liked</b>`:`<b>${c.vouchers} vouches</b>`;
  const why=c.why?`<div class="why">“${esc(c.why)}”</div>`:'';
  return `<div class="v"><div class="thumb"><img loading="lazy" src="https://i.ytimg.com/vi/${c.video_id}/mqdefault.jpg"><span class="dur">${m}:${s}</span></div><a class="t" href="https://www.youtube.com/watch?v=${c.video_id}" target="_blank" rel="noopener">${esc(c.title)}</a>${why}<div class="m">${signal} · ${esc(c.channel)} · ${c.game}</div></div>`}).join('')+(rows.length>600?`<div class="m">Showing the top 600 of ${rows.length.toLocaleString()} — filter by game to dig deeper.</div>`:'');
}
render();
</script></body></html>"""
    n_open_ch = len({r["channel"] for r in recs if r.get("source") == "youtube"})
    page = (page.replace("__BUCKETS__", json.dumps(BUCKETS)).replace("__GAMES__", json.dumps(games))
            .replace("__OPENCH__", str(n_open_ch))
            .replace("__BUILD__", datetime.datetime.now().strftime("%Y%m%d%H%M%S")))
    with open(os.path.join(OUT, "tcg", "index.html"), "w") as fh:
        fh.write(page)

    # hub
    hub = """<!doctype html><html><head><meta charset="utf-8"><title>The Vault</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{--serif:Georgia,serif;--sans:-apple-system,BlinkMacSystemFont,avenir,helvetica,arial,sans-serif;--text:#111;--dim:#555;--accent:#B44240}
body{font-family:var(--sans);color:var(--text);background:#fff;line-height:1.6}
.page{max-width:680px;margin:0 auto;padding:80px 24px}
h1{font-size:2.6rem;font-family:var(--serif)}
.tag{font-family:var(--serif);color:var(--dim);font-size:1.15rem;margin:10px 0 40px}
.doors{border-top:2px solid var(--text)}
.door{display:block;padding:26px 0;border-bottom:1px solid #eee;text-decoration:none;color:var(--text)}
.door:hover h2{background:var(--accent);color:#fff}
h2{font-family:var(--serif);font-size:1.5rem;text-decoration:underline;display:inline}
.door p{color:var(--dim);margin-top:6px;font-size:.95rem}
.foot{margin-top:60px;font-family:ui-monospace,monospace;font-size:.75rem;color:var(--dim)}
</style></head><body><div class="page">
<h1>The Vault</h1>
<div class="tag">Trading card game videos people actually vouch for — mined from two decades of human recommendations. No algorithm, no Shorts, no logins.</div>
<div class="doors">
<a class="door" href="/tcg/#learn"><h2>Learn the game</h2><p>__LEARN__ videos the community points newcomers to.</p></a>
<a class="door" href="/tcg/#openings"><h2>Pack openings</h2><p>__OPENINGS__ openings, ranked by how much viewers liked them.</p></a>
<a class="door" href="/tcg/#play"><h2>Real-life play</h2><p>__PLAY__ paper matches, from Pro Tour finals to kitchen-table Commander.</p></a>
<a class="door" href="/tcg/#culture"><h2>Culture &amp; stories</h2><p>__CULTURE__ essays, lore, history and legendary moments.</p></a>
</div>
<div class="foot">vault.tmrss.co · built by an agent and a person · github.com/tmrss-qs/tcgtube</div>
</div></body></html>"""
    for b, _, _ in BUCKETS:
        hub = hub.replace("__" + b.upper() + "__", f"{counts[b]:,}")
    with open(os.path.join(OUT, "index.html"), "w") as fh:
        fh.write(hub)

    rss([r for r in recs if r.get("source") == "reddit"], os.path.join(OUT, "tcg", "rss.xml"))
    print(f"site built -> {OUT}")
    print(f"  {len(recs):,} videos | " + " | ".join(f"{b}: {n:,}" for b, n in counts.items()) + f" | games: {games}")


if __name__ == "__main__":
    main()
