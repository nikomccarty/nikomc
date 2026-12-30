#!/usr/bin/env python3
"""Generate feed.xml from the archive list in essays.html.

Netlify runs this on every deploy (see netlify.toml), so the feed always
matches the archive. To run it by hand: python3 generate-feed.py

Titles, dates and order come from essays.html. Each item carries the full
essay, with margin notes turned into numbered notes at the end. Emails that
exist only on Buttondown are added when the feed is requested, by
netlify/edge-functions/feed.js.
"""

import html
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

SITE_URL = "https://nikomc.com"
FEED_TITLE = "Niko McCarty"
FEED_DESCRIPTION = "Writing on biology."
AUTHOR = "nsmccarty3@gmail.com (Niko McCarty)"

BASE = Path(__file__).resolve().parent
VOID = {"area", "br", "col", "embed", "hr", "img", "input", "link", "source", "track", "wbr"}
SKIP_TAGS = {"script", "style", "form", "input", "button", "canvas", "svg"}
ENTRY = re.compile(
    r'<span class="post-date">(\d{4}\.\d{2}\.\d{2})</span>\s*'
    r'<span class="post-title"><a href="(essays/[^"]+\.html)"[^>]*>(.*?)</a>', re.S)


class EssayBody(HTMLParser):
    """Copy the HTML inside <div class="post-body">, minus page-only parts."""

    def __init__(self, page_url):
        super().__init__(convert_charrefs=False)
        self.page_url = page_url
        self.stack = []      # open tags inside .post-body, as (tag, mode)
        self.inside = False
        self.body, self.notes, self.refs = [], [], 0

    def mode(self):
        return self.stack[-1][1] if self.stack else "keep"

    def emit(self, text):
        if not self.inside or self.mode() == "skip":
            return
        (self.notes[-1] if self.mode() == "note" else self.body).append(text)

    def handle_starttag(self, tag, attrs):
        classes = (dict(attrs).get("class") or "").split()
        if not self.inside:
            self.inside = "post-body" in classes
            return
        mode, shown = self.mode(), True
        if mode != "skip":
            if "sn-toggle" in classes:
                self.refs += 1
                self.emit(f"<sup>[{self.refs}]</sup>")
                mode = "skip"
            elif "sidenote" in classes:
                self.notes.append([])
                mode, shown = "note", False
            elif "interactive" in classes:
                self.emit(f'<p><a href="{self.page_url}"><em>See the interactive figure on nikomc.com</em></a></p>')
                mode = "skip"
            elif tag in SKIP_TAGS:
                mode = "skip"
        if mode != "skip" and shown:
            self.emit(self.absolute(self.get_starttag_text()))
        if tag not in VOID:
            self.stack.append((tag, mode))

    def handle_startendtag(self, tag, attrs):
        if self.inside and tag not in SKIP_TAGS:
            self.emit(self.absolute(self.get_starttag_text()))

    def handle_endtag(self, tag):
        if not self.inside or tag in VOID:
            return
        if not self.stack:           # the </div> that closes .post-body
            self.inside = False
            return
        if tag not in [t for t, _ in self.stack]:
            return
        while self.stack:
            open_tag, mode = self.stack[-1]
            parent = self.stack[-2][1] if len(self.stack) > 1 else "keep"
            if mode == parent:       # not the outer tag of a skipped part or a note
                self.emit(f"</{open_tag}>")
            self.stack.pop()
            if open_tag == tag:
                break

    def handle_data(self, data):
        self.emit(data)

    def handle_entityref(self, name):
        self.emit(f"&{name};")

    def handle_charref(self, name):
        self.emit(f"&#{name};")

    def absolute(self, tag_text):
        tag_text = re.sub(r'\b(href|src|poster)="([^"]*)"',
                          lambda m: f'{m[1]}="{urljoin(self.page_url, m[2])}"', tag_text)
        return re.sub(r'\s(?:class|id|style|onclick|loading)="[^"]*"', "", tag_text)

    def result(self):
        text = "".join(self.body)
        if self.notes:
            items = "".join(f"<li>{''.join(n).strip()}</li>" for n in self.notes)
            text += f"<hr><h3>Notes</h3><ol>{items}</ol>"
        return re.sub(r"\n\s*\n+", "\n", text).strip()


def plain(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def meta_description(page):
    m = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', page)
    return html.unescape(m[1]) if m else ""


def rfc822(dt):
    return dt.strftime("%a, %d %b %Y %H:%M:%S +0000")


def build_item(date, path, title):
    page = (BASE / path).read_text(encoding="utf-8")
    link = f"{SITE_URL}/{path}"
    parser = EssayBody(link)
    parser.feed(page)
    content = parser.result().replace("]]>", "]]]]><![CDATA[>")
    if not content:
        raise SystemExit(f"{path}: no essay text found")
    # Midday, so the date reads the same in American and European time zones
    when = datetime.strptime(date, "%Y.%m.%d").replace(hour=12, tzinfo=timezone.utc)
    # Essays copied from Buttondown keep its id, so RSS readers do not show them twice
    copied = re.search(r'<meta name="buttondown-guid" content="([^"]+)"', page)
    guid = html.escape(html.unescape(copied[1]), quote=False) if copied else link
    return when, f"""    <item>
      <title>{html.escape(plain(title), quote=False)}</title>
      <link>{link}</link>
      <guid isPermaLink="true">{guid}</guid>
      <description>{html.escape(meta_description(page), quote=False)}</description>
      <content:encoded><![CDATA[{content}]]></content:encoded>
      <pubDate>{rfc822(when)}</pubDate>
    </item>"""


def main():
    entries = ENTRY.findall((BASE / "essays.html").read_text(encoding="utf-8"))
    if not entries:
        raise SystemExit("No essays found in essays.html; feed.xml not changed")
    items = sorted((build_item(*e) for e in entries), key=lambda i: i[0], reverse=True)
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>{FEED_TITLE}</title>
    <link>{SITE_URL}</link>
    <description>{FEED_DESCRIPTION}</description>
    <language>en-us</language>
    <lastBuildDate>{rfc822(items[0][0])}</lastBuildDate>
    <atom:link href="{SITE_URL}/feed.xml" rel="self" type="application/rss+xml"/>
    <managingEditor>{AUTHOR}</managingEditor>
    <webMaster>{AUTHOR}</webMaster>
""" + "\n".join(xml for _, xml in items) + "\n  </channel>\n</rss>\n"
    (BASE / "feed.xml").write_text(feed, encoding="utf-8")
    print(f"feed.xml updated: {len(items)} essays, newest {items[0][0]:%Y-%m-%d}")


if __name__ == "__main__":
    main()
