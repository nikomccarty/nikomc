#!/usr/bin/env python3
"""Copy new Buttondown emails to the website as essays.

Two things run this. Netlify runs it on every build (netlify.toml), and Buttondown
starts a build whenever an email goes out, so the essay is live within minutes.
GitHub also runs it on a schedule (.github/workflows/buttondown.yml), which saves
the essay in the repository and catches anything Netlify missed. It reads the
public Buttondown feed, so it needs no password or key. For each email that
is not on the site yet it writes essays/SLUG.html, saves the images, and adds
the essay to essays.html. Each email is copied once: later edits on the website
are never overwritten, and an essay deleted from the site does not come back.

  python3 scripts/import-buttondown.py             copy new emails
  python3 scripts/import-buttondown.py --dry-run   only say what would be copied

scripts/buttondown-imported.json holds the start date, the emails already
copied, "skip" for emails to leave off the site (use the email's address on
buttondown.com), and "problems" for emails that could not be copied. A problem
fails the run once, so GitHub sends one alert, and is retried quietly after that.
"""

import argparse
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

FEED = "https://buttondown.com/nikomc/rss"
SITE = "https://nikomc.com"
TIMEZONE = ZoneInfo("America/Los_Angeles")
WORDS_PER_MINUTE = 230
MAX_IMAGE = 20 * 1024 * 1024
FEED_WAIT = 180            # seconds to wait for a just-sent email to reach the feed

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "scripts" / "buttondown-imported.json"
ARCHIVE = ROOT / "essays.html"

VOID = {"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
INLINE = {"a", "em", "strong", "s", "code", "sup", "sub", "br"}
BLOCK = {"p", "h2", "h3", "h4", "blockquote", "ul", "ol", "li", "hr", "pre", "figure", "figcaption",
         "img", "iframe", "table", "thead", "tbody", "tr", "th", "td"}
RENAME = {"b": "strong", "i": "em", "del": "s", "strike": "s", "h1": "h2", "h5": "h4", "h6": "h4"}
DROP = {"script", "style", "form", "input", "button", "svg", "canvas", "noscript", "template", "object"}
VIDEO_HOSTS = {"www.youtube.com", "youtube.com", "www.youtube-nocookie.com", "player.vimeo.com"}
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif", "image/avif": "avif"}
ENTITIES = {"\u201c": "&#8220;", "\u201d": "&#8221;", "\u2018": "&#8216;", "\u2019": "&#8217;",
            "\u2014": "&mdash;", "\u2013": "&ndash;", "\u00b0": "&#176;", "\u00a0": "&nbsp;"}


# ---------- A small HTML tree ----------

class Node:
    def __init__(self, tag, attrs=None):
        self.tag, self.attrs, self.children = tag, dict(attrs or {}), []

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def text(self):
        return "".join(c if isinstance(c, str) else c.text() for c in self.children)

    def classes(self):
        return (self.attrs.get("class") or "").split()


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def parse(source):
    builder = TreeBuilder()
    builder.feed(source)
    builder.close()
    return builder.root


# ---------- Text helpers ----------

def escape(text):
    return "".join(ENTITIES.get(c, c) for c in html.escape(text, quote=False))


def attribute(text):
    return html.escape(text, quote=True)


def squash(text):
    return re.sub(r"\s+", " ", text).strip()


def same_title(a, b):
    """Same words in the same order, ignoring case, punctuation and quote style."""
    words = lambda t: re.findall(r"[a-z0-9]+", re.sub(r"[\u2018\u2019']", "", t.lower()))
    return bool(words(a)) and words(a) == words(b)


def clean_url(url):
    """Remove only the utm_ tags that Buttondown's feed adds."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https", "mailto"):
        return ""
    if "utm_source=nikomc" not in parts.query:
        return url.strip()
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.startswith("utm_")]
    return urlunsplit(parts._replace(query=urlencode(kept)))


# ---------- Email HTML to essay HTML ----------

class Converter:
    def __init__(self, body, slug, save_image):
        self.root = parse(body)
        self.slug = slug
        self.save_image = save_image
        self.images = 0
        self.notes_used = 0
        self.notes = self.take_footnotes()

    def take_footnotes(self):
        """Lift the footnote list out of the text and index it by id."""
        wanted = {self.reference(n) for n in self.root.walk()} - {None}
        notes = {}

        def visit(node):
            kept = []
            for child in node.children:
                if isinstance(child, Node):
                    if child.tag == "li" and (child.attrs.get("id") in wanted):
                        notes[child.attrs["id"]] = child
                        continue
                    before = len(notes)
                    visit(child)
                    # A list or box that held only footnotes goes too, with its line
                    if len(notes) > before and not child.text().strip():
                        if kept and isinstance(kept[-1], Node) and kept[-1].tag == "hr":
                            kept.pop()
                        continue
                kept.append(child)
            node.children = kept

        visit(self.root)
        missing = wanted - set(notes)
        if missing:
            raise ValueError(f"footnote text not found for {sorted(missing)}")
        return notes

    @staticmethod
    def reference(node):
        """The footnote id if this <sup> is a footnote number, else None."""
        if node.tag != "sup":
            return None
        for child in node.walk():
            href = child.attrs.get("href") or ""
            if child.tag == "a" and ("footnote-ref" in child.classes() or href.startswith("#fn")):
                return href.split("#", 1)[-1]
        return None

    def sidenote(self, note_id):
        self.notes_used += 1
        n = self.notes_used
        paragraphs = [c for c in self.notes[note_id].children if isinstance(c, Node) and c.tag == "p"]
        parts = [self.inline(p) for p in paragraphs] if paragraphs else [self.inline(self.notes[note_id])]
        text = "<br><br>".join(p for p in (part.strip() for part in parts) if p)
        return (f'<label for="sn-{n}" class="sn-toggle"></label>'
                f'<input type="checkbox" id="sn-{n}" class="sn-checkbox">'
                f'<span class="sidenote">{text}</span>')

    def inline(self, node):
        """Note text: keep links and emphasis, flatten everything else."""
        out = []
        for child in node.children:
            if isinstance(child, str):
                out.append(escape(re.sub(r"\s+", " ", child)))
            elif "footnote-backref" in child.classes() or child.tag in DROP:
                continue
            else:
                out.append(self.wrap(child, self.inline(child), INLINE))
        return re.sub(r"(\s|&nbsp;|\u21a9\ufe0e?)+$", "", "".join(out)) if node.tag in ("p", "li") else "".join(out)

    def wrap(self, node, inner, allowed):
        tag = RENAME.get(node.tag, node.tag)
        if tag not in allowed:
            return inner
        if tag == "br":
            return "<br>"
        if tag == "a":
            url = clean_url(node.attrs.get("href") or "")
            if not url or not inner.strip():
                return inner
            inside = url.startswith((SITE, "mailto:"))
            return f'<a href="{attribute(url)}"' + ("" if inside else ' target="_blank" rel="noopener"') + f">{inner}</a>"
        if not inner.strip():
            return inner
        return f"<{tag}>{inner}</{tag}>"

    def render(self, node, pre=False):
        out = []
        for child in node.children:
            if isinstance(child, str):
                out.append(escape(child if pre else re.sub(r"\s+", " ", child)))
                continue
            tag = RENAME.get(child.tag, child.tag)
            if tag in DROP or "subscribe-form" in child.classes():
                continue
            note_id = self.reference(child)
            if note_id is not None:
                out.append(self.sidenote(note_id))
            elif tag == "img":
                out.append(self.image(child))
            elif tag == "iframe":
                out.append(self.video(child))
            elif tag == "hr":
                out.append("\n<hr>\n")
            elif tag in BLOCK:
                inner = self.render(child, pre or tag == "pre")
                inner = inner if tag == "pre" else inner.strip()
                if tag == "p" and self.is_online_link(child):
                    continue
                if not inner:
                    continue
                if tag == "p" and re.fullmatch(r"(\s*<(figure|iframe)\b.*?</\2>\s*)+", inner, re.S):
                    out.append(f"\n{inner}\n")       # an image alone on a line is not a paragraph
                elif tag == "figure":
                    out.append("\n<figure>\n" + re.sub(r"</?figure>", "", inner).strip() + "\n</figure>\n")
                else:
                    span = "".join(f' {k}="{int(child.attrs[k])}"' for k in ("colspan", "rowspan")
                                   if (child.attrs.get(k) or "").isdigit())
                    if tag == "ol" and (child.attrs.get("start") or "").isdigit():
                        span = f' start="{child.attrs["start"]}"'
                    out.append(f"\n<{tag}{span}>{inner}</{tag}>\n")
            else:
                out.append(self.wrap(child, self.render(child, pre), INLINE))
        return "".join(out)

    @staticmethod
    def is_online_link(node):
        """Emails can open with a 'Read this essay online' link; the site does not need it."""
        text = squash(node.text()).lower()
        return len(text) < 60 and text.startswith("read this") and "online" in text

    def image(self, node):
        src = node.attrs.get("src") or ""
        if not src.startswith("https://"):
            return ""
        self.images += 1
        path = self.save_image(src, self.slug, self.images)
        alt = attribute(squash(node.attrs.get("alt") or ""))
        return f'\n<figure>\n<img src="{attribute(path)}" alt="{alt}" loading="lazy">\n</figure>\n'

    @staticmethod
    def video(node):
        src = node.attrs.get("src") or ""
        src = "https:" + src if src.startswith("//") else src
        parts = urlsplit(src)
        if parts.scheme != "https" or parts.hostname not in VIDEO_HOSTS:
            return ""
        return f'\n<iframe src="{attribute(src)}" title="Video" loading="lazy" allowfullscreen></iframe>\n'

    def convert(self):
        body = self.render(self.root)
        body = re.sub(r"[ \t]*\n\s*", "\n", body).strip() if "<pre" not in body else body.strip()
        body = re.sub(r"<li><p>((?:(?!</?p>|</li>).)*)</p></li>", r"<li>\1</li>", body, flags=re.S)
        if self.notes_used < len(self.notes):
            raise ValueError("some footnotes were not placed")
        return re.sub(r"(</(?:p|h2|h3|h4|blockquote|ul|ol|figure|iframe|table|pre)>|<hr>)\n(?=<(?:p|h2|h3|h4|blockquote|ul|ol|figure|iframe|table|pre|hr))",
                      r"\1\n\n", body)


# ---------- Images ----------

def fetch(url, limit, timeout=30, tries=3):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; website importer)"})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read(limit + 1)
                kind = response.headers.get_content_type()
            break
        except OSError as error:        # includes HTTP errors and timeouts
            refused = isinstance(error, urllib.error.HTTPError) and error.code < 500 and error.code != 429
            if refused or attempt == tries:
                raise
            time.sleep(5 * attempt)
    if len(data) > limit:
        raise ValueError(f"{url} is larger than {limit // 1024 // 1024} MB")
    return data, kind


def image_saver(files):
    def save(url, slug, number):
        parts = urlsplit(url)
        ours = (parts.hostname or "").endswith(("buttondown.email", "buttondown.com"))
        source = urlunsplit(parts._replace(query="w=1600&fit=max")) if ours else url
        try:
            data, kind = fetch(source, MAX_IMAGE)
            extension = IMAGE_TYPES[kind]
        except Exception as error:
            if ours:
                raise ValueError(f"image {number} could not be saved: {error}") from error
            return url          # another site's image: link to it as the email does
        path = f"images/essays/{slug}/image-{number}.{extension}"
        files[path] = data
        return "../" + path
    return save


# ---------- Building the page ----------

HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="{description}">
  <meta name="post-tag" content="essay">
  <meta name="buttondown-guid" content="{guid}">
  <title>{title} — Niko McCarty</title>
  <link rel="icon" type="image/svg+xml" href="../favicon.svg">
  <script>
    (function(){{var t=localStorage.getItem('theme')||(window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');document.documentElement.setAttribute('data-theme',t);}})();
  </script>
  <link rel="stylesheet" href="../css/style.css">
{analytics}
  <link rel="canonical" href="{url}">
  <meta name="author" content="Niko McCarty">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="Niko McCarty">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{description}">
  <meta property="og:url" content="{url}">
  <meta property="og:image" content="{image}">
  <meta name="twitter:card" content="{card}">
  <meta name="twitter:site" content="@NikoMcCarty">
  <meta name="twitter:creator" content="@NikoMcCarty">
  <meta name="twitter:title" content="{title}">
  <meta name="twitter:description" content="{description}">
  <meta name="twitter:image" content="{image}">
  <script type="application/ld+json">
{json_ld}
  </script>
</head>
"""


def build_page(title, body, slug, guid, when):
    template = (ROOT / "essays" / "_template.html").read_text(encoding="utf-8")
    analytics = re.search(r"  <script async src=\"https://www\.googletagmanager.*?</script>\n  <script>.*?</script>",
                          template, re.S)
    frame = re.search(r"(<body>.*?<div class=\"post-body\">\n).*?(\n        </div>\n      </main>.*)", template, re.S)
    if not analytics or not frame:
        raise ValueError("essays/_template.html has changed shape; the importer needs updating")

    root = parse(body)
    paragraphs = []
    for node in root.walk():
        if node.tag == "p":
            node.children = [c for c in node.children if not (isinstance(c, Node) and "sidenote" in c.classes())]
            paragraphs.append(squash(node.text()))
    summary = next((p for p in paragraphs if len(p) > 60), paragraphs[0] if paragraphs else title)
    if len(summary) > 200:
        summary = re.sub(r"\W*\s\S*$", "", summary[:200]) + "\u2026"

    image = re.search(r'<img src="\.\./([^"]+)"', body)
    url = f"{SITE}/essays/{slug}.html"
    date = when.strftime("%Y-%m-%d")
    json_ld = json.dumps({
        "@context": "https://schema.org", "@type": "BlogPosting", "headline": title, "description": summary,
        "url": url, "author": {"@type": "Person", "name": "Niko McCarty", "url": f"{SITE}/about.html"},
        "publisher": {"@type": "Person", "name": "Niko McCarty"}, "mainEntityOfPage": url,
        "datePublished": date, "dateModified": date}, indent=2, ensure_ascii=False).replace("</", "<\\/")
    head = HEAD.format(
        title=attribute(title), description=attribute(summary), guid=attribute(guid), url=url,
        image=f"{SITE}/{image[1]}" if image else f"{SITE}/favicon.svg",
        card="summary_large_image" if image else "summary", analytics=analytics[0], json_ld=json_ld)

    words = len(re.sub(r"<[^>]+>", " ", body).split())
    minutes = max(1, round(words / WORDS_PER_MINUTE))
    top = re.sub(r"\s*<!--.*?-->", "", frame[1], flags=re.S)
    bottom = re.sub(r"\n\s*<!--.*?-->", "", frame[2], flags=re.S)
    for old, new in (("<h1>TITLE</h1>", f"<h1>{escape(title)}</h1>"),
                     ("DATE &middot; X min read", f"{when:%B} {when.day}, {when.year} &middot; {minutes} min read")):
        if old not in top:
            raise ValueError(f"essays/_template.html no longer contains {old!r}")
        top = top.replace(old, new)
    return f"{head}{top}\n{body}\n{bottom}"


ENTRY = re.compile(r'          <li data-tag="[^"]*".*?</li>\n', re.S)      # essays and posts from X


def add_to_archive(archive, title, slug, when):
    """Insert the essay so that essays.html stays newest first."""
    stamp = when.strftime("%Y.%m.%d")
    entry = (f'          <li data-tag="essay" data-title="{attribute(title.lower())}">\n'
             f'            <span class="post-date">{stamp}</span>\n'
             f'            <span class="post-title"><a href="essays/{slug}.html">{escape(title)}</a></span>\n'
             f"          </li>\n")
    entries = list(ENTRY.finditer(archive))
    if not entries:
        raise ValueError("no essays found in essays.html")
    for match in entries:
        if re.search(r'post-date">([\d.]+)<', match[0])[1] <= stamp:
            return archive[:match.start()] + entry + archive[match.start():]
    return archive[:entries[-1].end()] + entry + archive[entries[-1].end():]


def archive_titles(archive):
    """Titles of the essays. Posts from X (notes/) don't count: an email may share a title with one."""
    return [html.unescape(re.sub(r"<[^>]+>", "", t)) for t in re.findall(r'class="post-title"><a href="essays/[^>]*>(.*?)</a>', archive)]


def make_slug(link, title, guid):
    match = re.search(r"/archive/([^/?#]+)", link)
    raw = match[1] if match else title
    raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:80].strip("-")
    if not slug:
        raise ValueError(f"no usable web address for {title!r}")
    candidate, n = slug, 2
    while True:
        page = ROOT / "essays" / f"{candidate}.html"
        # A page left over from an earlier build of this same email is replaced, not numbered
        if not page.exists() or f'name="buttondown-guid" content="{attribute(guid)}"' in page.read_text(encoding="utf-8"):
            return candidate
        candidate, n = f"{slug}-{n}", n + 1


# ---------- Main ----------

def save_state(state):
    STATE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def import_new(feed_xml, dry_run=False):
    state = json.loads(STATE.read_text(encoding="utf-8"))
    start = datetime.fromisoformat(state["start"]).astimezone(timezone.utc)
    done = {entry["guid"] for entry in state["imported"]} | set(state["skip"])
    items = []
    for item in ET.fromstring(feed_xml).iter("item"):
        field = lambda name: (item.findtext(name) or "").strip()
        items.append((parsedate_to_datetime(field("pubDate")), field("title"), field("link"),
                      field("guid") or field("link"), field("description")))

    copied, failed = [], []
    for when, title, link, guid, body in sorted(items, key=lambda i: i[0]):
        archive = ARCHIVE.read_text(encoding="utf-8")
        if when < start or guid in done or link in done:
            continue
        if urlsplit(link).hostname in ("nikomc.com", "www.nikomc.com"):
            continue            # the email itself points at an essay already on the site
        if any(same_title(title, t) for t in archive_titles(archive)):
            print(f"Already on the website: {title}")
            continue
        try:
            files = {}
            slug = make_slug(link, title, guid)
            content = Converter(body, slug, image_saver(files)).convert()
            if not content:
                raise ValueError("the email has no text")
            local = when.astimezone(TIMEZONE)
            page = build_page(title, content, slug, guid, local)
            archive = add_to_archive(archive, title, slug, local)
        except Exception as error:      # leave this one out; carry on with the rest
            message = f"{title}: {error}"
            print(f"::error::NOT COPIED: {message}")
            if state["problems"].get(guid) != message:
                failed.append(title)
                if not dry_run:
                    state["problems"][guid] = message
                    save_state(state)
            continue
        copied.append(title)
        print(f"{'Would copy' if dry_run else 'Copied'}: {title} -> essays/{slug}.html ({len(files)} images)")
        if dry_run:
            continue
        for path, data in files.items():
            (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
            (ROOT / path).write_bytes(data)
        (ROOT / "essays" / f"{slug}.html").write_text(page, encoding="utf-8")
        ARCHIVE.write_text(archive, encoding="utf-8")
        state["imported"].append({"guid": guid, "file": f"essays/{slug}.html", "date": f"{local:%Y-%m-%d}"})
        state["problems"].pop(guid, None)
        save_state(state)
    if not copied and not failed:
        print("Nothing new on Buttondown")
    return copied, failed


def has_recent_email(feed_xml, now=None):
    """True if the newest email in the feed went out in the last hour."""
    dates = [parsedate_to_datetime(i.findtext("pubDate")) for i in ET.fromstring(feed_xml).iter("item")]
    return bool(dates) and max(dates) > (now or datetime.now(timezone.utc)) - timedelta(hours=1)


def fetch_feed():
    """Read the feed. If Buttondown started this build, give a just-sent email time to appear."""
    feed = fetch(FEED, 50 * 1024 * 1024)[0]
    if any(name.startswith("INCOMING_HOOK_") for name in os.environ):      # set by Netlify build hooks
        deadline = time.monotonic() + FEED_WAIT
        while not has_recent_email(feed) and time.monotonic() < deadline:
            print("The new email is not in the feed yet; checking again in 15 seconds", flush=True)
            time.sleep(15)
            feed = fetch(FEED, 50 * 1024 * 1024)[0]
    return feed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--feed", help="read a saved feed file instead of Buttondown (for testing)")
    args = parser.parse_args()
    try:
        feed = Path(args.feed).read_bytes() if args.feed else fetch_feed()
    except urllib.error.HTTPError as error:
        if error.code < 500 and error.code != 429:
            raise                       # the feed has moved or been switched off: worth an alert
        sys.exit(print(f"::warning::Buttondown is unavailable ({error}); trying again next time"))
    except OSError as error:
        sys.exit(print(f"::warning::Buttondown is unavailable ({error}); trying again next time"))
    _, failed = import_new(feed, args.dry_run)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
