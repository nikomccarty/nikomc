/* main.js — shared across all pages */
(function () {
  'use strict';

  /* --------------------------------------------------------
     Dark / light mode
     - Reads saved preference from localStorage.
     - Falls back to system preference (prefers-color-scheme).
     - Applies theme before first paint by setting data-theme
       on <html> immediately (no flash).
  -------------------------------------------------------- */
  var STORAGE_KEY = 'theme';

  function getPreferred() {
    var saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'dark' || saved === 'light') return saved;
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem(STORAGE_KEY, theme);
  }

  /* Apply immediately on load */
  applyTheme(getPreferred());

  /* Wire up the toggle button once DOM is ready */
  document.addEventListener('DOMContentLoaded', function () {
    var btn = document.getElementById('theme-toggle');
    if (!btn) return;

    btn.addEventListener('click', function () {
      var current = document.documentElement.getAttribute('data-theme');
      applyTheme(current === 'dark' ? 'light' : 'dark');
    });
  });

  /* --------------------------------------------------------
     Hamburger nav toggle (mobile)
  -------------------------------------------------------- */
  var hamburger = document.getElementById('hamburger');
  var nav       = document.getElementById('main-nav');

  if (hamburger && nav) {
    hamburger.addEventListener('click', function () {
      var open = nav.classList.toggle('is-open');
      hamburger.setAttribute('aria-expanded', open ? 'true' : 'false');
      hamburger.querySelector('.icon-open').style.display  = open ? 'none' : '';
      hamburger.querySelector('.icon-close').style.display = open ? ''     : 'none';
    });

    nav.addEventListener('click', function (e) {
      if (e.target.tagName === 'A') {
        nav.classList.remove('is-open');
        hamburger.setAttribute('aria-expanded', 'false');
        hamburger.querySelector('.icon-open').style.display  = '';
        hamburger.querySelector('.icon-close').style.display = 'none';
      }
    });
  }

  /* --------------------------------------------------------
     Text search and the Essays / From X / All filter on the
     archive page (essays.html). It opens on Essays;
     essays.html#x opens on From X, and #all on everything.
  -------------------------------------------------------- */
  var searchInput = document.getElementById('search-input');
  var postList    = document.getElementById('post-list');
  var noResults   = document.getElementById('no-results');

  if (postList) {
    var items = Array.prototype.slice.call(postList.querySelectorAll('li[data-tag]'));

    var filterButtons = Array.prototype.slice.call(document.querySelectorAll('#post-filter button'));
    var filter = 'essay';

    function applySearch() {
      var query   = searchInput ? searchInput.value.toLowerCase().trim() : '';
      var visible = 0;

      items.forEach(function (li) {
        var title = (li.getAttribute('data-title') || '').toLowerCase();
        var text  = li.textContent.toLowerCase();
        var match = (filter === 'all' || li.getAttribute('data-tag') === filter) &&
          (!query || title.indexOf(query) !== -1 || text.indexOf(query) !== -1);

        li.style.display = match ? '' : 'none';
        if (match) visible++;
      });

      if (noResults) {
        noResults.style.display = visible === 0 ? '' : 'none';
      }
    }

    if (searchInput) {
      searchInput.addEventListener('input', applySearch);
    }

    function setFilter(name) {
      filter = name;
      filterButtons.forEach(function (b) {
        b.setAttribute('aria-pressed', String(b.getAttribute('data-filter') === name));
      });
      applySearch();
    }

    function filterFromHash() {
      var name = window.location.hash.slice(1);
      var known = filterButtons.some(function (b) { return b.getAttribute('data-filter') === name; });
      setFilter(known ? name : 'essay');
    }

    filterButtons.forEach(function (b) {
      b.addEventListener('click', function () {
        var name = b.getAttribute('data-filter');
        setFilter(name);
        history.replaceState(null, '', name === 'essay' ? window.location.pathname : '#' + name);
      });
    });

    window.addEventListener('hashchange', filterFromHash);
    filterFromHash();
  }

  /* --------------------------------------------------------
     Mobile sidenotes — collect all sidenotes from .post-body
     and render them as a numbered list at the article footer.
     Only runs when the viewport is mobile-width (≤780px).
  -------------------------------------------------------- */
  function buildMobileSidenotes() {
    var postBody = document.querySelector('.post-body');
    if (!postBody) return;

    var sidenotes = Array.prototype.slice.call(postBody.querySelectorAll('.sidenote'));
    if (sidenotes.length === 0) return;

    var footer = document.querySelector('.sn-footer');
    if (footer) footer.parentNode.removeChild(footer);

    var section = document.createElement('div');
    section.className = 'sn-footer';

    var label = document.createElement('p');
    label.className = 'sn-footer-label';
    label.textContent = 'Notes';
    section.appendChild(label);

    var list = document.createElement('ol');
    list.className = 'sn-footer-list';

    sidenotes.forEach(function (sn, i) {
      var li = document.createElement('li');

      var num = document.createElement('span');
      num.className = 'sn-footer-num';
      num.textContent = (i + 1) + '.';

      var text = document.createElement('span');
      text.innerHTML = sn.innerHTML.replace(/^\d+\s*/, '');

      li.appendChild(num);
      li.appendChild(text);
      list.appendChild(li);
    });

    section.appendChild(list);
    postBody.appendChild(section);
  }

  document.addEventListener('DOMContentLoaded', function () {
    buildMobileSidenotes();
    var mq = window.matchMedia('(max-width: 780px)');
    mq.addEventListener('change', buildMobileSidenotes);
  });

  /* --------------------------------------------------------
     Homepage recent posts — show the first 5 items of the
     archive in essays.html, which is kept newest first.
     Runs only when #post-list-home exists.
  -------------------------------------------------------- */
  var homeList = document.getElementById('post-list-home');

  if (homeList) {
    fetch('essays.html').then(function (r) { return r.text(); }).then(function (html) {
      var doc = new DOMParser().parseFromString(html, 'text/html');
      var items = Array.prototype.slice.call(doc.querySelectorAll('#post-list li[data-tag="essay"]'), 0, 5);
      items.forEach(function (li) {
        homeList.appendChild(document.importNode(li, true));
      });
    }).catch(function () {
      /* silently fail — list stays empty */
    });
  }

  /* --------------------------------------------------------
     Active nav link — posts in /essays/ highlight "Essays".
     Top-level pages set class="active" in markup.
  -------------------------------------------------------- */
  if (nav && /\/(essays|notes)\//.test(window.location.pathname)) {
    nav.querySelectorAll('a[href$="essays.html"]').forEach(function (a) {
      a.classList.add('active');
    });
  }

}());
