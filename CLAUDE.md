# CLAUDE.md — nikomc.com

## About this project

Static HTML/CSS/JS personal site for Niko McCarty — writer on biology. No build system, no framework, no package manager. All pages are hand-edited HTML. Source: `https://github.com/nikomccarty/nikomc.git`. Netlify publishes every push to `main` (settings in `netlify.toml`).

## Stack — always use these, never suggest alternatives

- **Language:** Vanilla HTML, CSS, JavaScript (no TypeScript, no bundler)
- **Styling:** Single stylesheet at `css/style.css`
- **JS:** Single script at `js/main.js`
- **Hosting:** Netlify. Static files, plus one edge function for the RSS feed
- **Git remote:** HTTPS — user must run `git push` themselves unless credentials are available in the session

## Site structure

- `essays/` — all essays, long and short; `essays.html` is the single archive
- `notes/` — every post of 250+ words first published on X, copied from the X archive on 2026-12-30 (posts that are already essays are not repeated). Listed in `essays.html` with `data-tag="x"` and a small X logo (`.x-mark`), in one list with the essays, sorted by date, with no filter. They stay out of the homepage list and the RSS feed, which only read essays. Images are in `images/notes/`
- `manifesto/` — "Big Ideas" individual pages
- `drafts/` — hidden work-in-progress files (not linked from any listing)
- `images/essays/` — essay images, organized by slug subfolder
- `css/style.css` — all styles; sidenote, link-card, and responsive rules are here
- `js/main.js` — theme toggle, mobile sidenotes, homepage recent posts, search
- `generate-feed.py` — builds `feed.xml` from `essays.html`; Netlify runs it on every push
- `netlify/edge-functions/feed.js` — adds Buttondown-only emails to `/feed.xml` when it is requested
- `scripts/import-buttondown.py` — copies new public Buttondown emails to `essays/` and `essays.html`. Netlify runs it on every build, and a Buttondown webhook starts a build when an email goes out. GitHub also runs it every few hours (`.github/workflows/buttondown.yml`) to save the essay in this repository. Each email is copied once, so edit the website copy freely. Start date, skipped emails and problems are in `scripts/buttondown-imported.json`
- `_redirects` — old addresses (`/shortform` goes to `/essays`)

## Key conventions

**Publishing an essay:**
1. Copy `essays/_template.html`, which has the Asimov Press banner, header, byline and signup form
2. Add a `<li>` entry at the top of the list in `essays.html` (keep it newest first)
3. The homepage and the RSS feed both read `essays.html`, so nothing else needs updating

New Buttondown emails are added automatically, so run `git pull` before editing. `essays/_template.html` is also the frame for those pages: keep its `TITLE`, `DATE &middot; X min read` and `post-body` markers.

**Hiding an essay:** Remove the listing entry and the back-link. File remains accessible by direct URL.

**Sidenotes:** Use `<label for="sn-N" class="sn-toggle">` + `<input type="checkbox" id="sn-N" class="sn-checkbox">` + `<span class="sidenote">` inside the relevant `<p>`. CSS auto-numbers via `counter-increment: sidenote-counter`. Number IDs in document order (sn-1 = first appearance, etc.). Mobile footer is built by `main.js`.

**Encoding:** Always use HTML entities for curly quotes (`&#8220;` `&#8221;` `&#8217;`), em dashes (`&mdash;`), and degree symbols (`&#176;`).

## Communication defaults

- Start every response with the actual answer. No filler phrases ("Great!", "Of course!", "Certainly!").
- Match length to complexity. Short questions get short answers. No padding or closing restatements.
- For significant tasks, show 2–3 approaches and wait for a choice before proceeding.
- If uncertain about any fact, say so explicitly before including it. Never fill gaps with plausible-sounding information.

## Behavior rules

- **Only touch files directly related to the current task.** Do not refactor, rename, or "improve" anything not explicitly requested. If something elsewhere is worth fixing, mention it in a note — do not touch it.
- **Before significantly altering existing content** (rewriting sections, removing paragraphs, restructuring): stop, describe what will change and why, wait for confirmation.
- **Before deleting files, overwriting code, or removing dependencies:** list exactly what will be affected and ask for explicit confirmation. Only proceed after a yes in the current message.
- **Deploying/pushing, external API calls, and irreversible commands** require explicit in-session confirmation. "You mentioned this earlier" is not confirmation.
- **Never send, post, publish, or share anything** (emails, social posts, etc.) without explicit confirmation in the current message.
- After coding tasks, end with: files changed / what was modified / files intentionally not touched / follow-up needed.

## Karpathy's 4 rules

1. **Ask, don't assume.** If something is unclear, ask before writing a single line. Never make silent assumptions about intent, architecture, or requirements.
2. **Simplest solution first.** Always implement the simplest thing that could work. Do not add abstractions or flexibility that weren't explicitly requested.
3. **Don't touch unrelated code.** If a file or function is not directly part of the current task, do not modify it — even if it could be improved.
4. **Flag uncertainty explicitly.** If not confident about an approach or technical detail, say so before proceeding. Confidence without certainty causes more damage than admitting a gap.
