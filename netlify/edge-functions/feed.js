// Adds Buttondown emails to https://nikomc.com/feed.xml as soon as they go out.
//
// The base feed is feed.xml, built from essays.html on every deploy. This runs
// when the feed is requested, reads Buttondown's public feed, and adds any post
// that is not already on the site. If Buttondown is unreachable, readers get
// the base feed.

const BUTTONDOWN_FEED = 'https://buttondown.com/nikomc/rss';
const HIDDEN = ['just a test here.'];

const itemsOf = (xml) => xml.match(/<item>[\s\S]*?<\/item>/g) || [];

const field = (item, name) => {
  const m = item.match(new RegExp('<' + name + '[^>]*>([\\s\\S]*?)</' + name + '>'));
  return m ? m[1].trim() : '';
};

const unescapeXml = (s) => s
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
  .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
  .replace(/&#x([0-9a-f]+);/gi, (_, n) => String.fromCodePoint(parseInt(n, 16)))
  .replace(/&apos;/g, "'").replace(/&amp;/g, '&');

const words = (title) => new Set(
  unescapeXml(title).toLowerCase().replace(/[’']/g, '').match(/[a-z0-9]+/g) || []);

// Same post if nearly all the words in the two titles match. A different number
// means a different post, as in "Part I" and "Part II".
const sameTitle = (a, b) => {
  const x = words(a), y = words(b);
  if (!x.size || !y.size) return false;
  const differs = [...x].filter((w) => !y.has(w)).concat([...y].filter((w) => !x.has(w)));
  if (differs.some((w) => /^(\d+|[ivx]+)$/.test(w))) return false;
  const shared = [...x].filter((w) => y.has(w)).length;
  return shared / Math.max(x.size, y.size) >= 0.8;
};

const sameLink = (a, b) => {
  const key = (u) => u.replace(/^https?:\/\/(www\.)?/, '').replace(/[?#].*$/, '')
    .replace(/\.html$/, '').replace(/\/$/, '');
  return key(a) === key(b);
};

// Buttondown's own feed adds utm_ tags to links; put the original links back
const cleanLinks = (html) => html
  .replace(/href="([^"]*)"/g, (_, url) => {
    const [base, hash] = url.split('#');
    const [path, query] = base.split('?');
    const kept = (query || '').split(/&amp;|&/).filter((p) => p && !p.startsWith('utm_'));
    return 'href="' + path + (kept.length ? '?' + kept.join('&amp;') : '') + (hash ? '#' + hash : '') + '"';
  })
  .replace(/ style="[^"]*"/g, '')
  .replace(/<div class="subscribe-form"><\/div>/g, '');

const toItem = (item) => {
  const html = cleanLinks(unescapeXml(field(item, 'description')));
  const text = unescapeXml(html.replace(/<figcaption[\s\S]*?<\/figcaption>/g, '').replace(/<[^>]+>/g, ' '))
    .replace(/\s+/g, ' ').trim();
  const summary = (text.length > 240 ? text.slice(0, 240).replace(/\s\S*$/, '') + '…' : text)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return `<item>
      <title>${field(item, 'title')}</title>
      <link>${field(item, 'link')}</link>
      <guid isPermaLink="true">${field(item, 'guid')}</guid>
      <description>${summary}</description>
      <content:encoded><![CDATA[${html.replace(/\]\]>/g, ']]]]><![CDATA[>')}]]></content:encoded>
      <pubDate>${field(item, 'pubDate')}</pubDate>
    </item>`;
};

export const merge = (siteXml, buttondownXml) => {
  const site = itemsOf(siteXml);
  const added = itemsOf(buttondownXml).filter((b) => {
    const title = field(b, 'title');
    return !HIDDEN.includes(unescapeXml(title).toLowerCase()) && !site.some((s) =>
      field(s, 'guid') === field(b, 'guid') || sameLink(field(s, 'link'), field(b, 'link')) || sameTitle(field(s, 'title'), title));
  }).map(toItem);
  if (!added.length) return siteXml;

  const time = (i) => Date.parse(field(i, 'pubDate')) || 0;
  const all = site.concat(added).sort((a, b) => time(b) - time(a));
  const start = siteXml.indexOf('<item>');
  const end = siteXml.lastIndexOf('</item>') + '</item>'.length;
  return (siteXml.slice(0, start) + all.join('\n    ') + siteXml.slice(end))
    .replace(/<lastBuildDate>[^<]*/, () => '<lastBuildDate>' + field(all[0], 'pubDate'));
};

export default async (request, context) => {
  const base = await context.next();
  if (request.method !== 'GET' || base.status !== 200) return base;

  const siteXml = await base.text();
  let xml = siteXml;
  try {
    const res = await fetch(BUTTONDOWN_FEED, { signal: AbortSignal.timeout(5000) });
    if (res.ok) xml = merge(siteXml, await res.text());
  } catch (err) {
    console.log('Buttondown feed not added:', err.message);
  }
  return new Response(xml, {
    headers: {
      'content-type': 'application/rss+xml; charset=utf-8',
      'cache-control': 'public, max-age=0, must-revalidate',
      'netlify-cdn-cache-control': 'public, s-maxage=600',
    },
  });
};

export const config = { path: '/feed.xml', cache: 'manual', onError: 'bypass' };
