#!/usr/bin/env python3
"""wire-guides-footer.py — give every served page one path to the guides.

Why this exists (measured 2026-12-10 23:xx by the site lane):
the three guides (/guides/ and /en/guides/ + four article pages) were live and 200,
in the sitemap, and linked only from the two specimen pages.  No other page on the
site — not the home page, not /services/, not /data/ — contained a single link to a
guide.  A reader landing anywhere but the guides index had no route to them, and a
crawler saw them as near-orphans carried only by the sitemap.

The insertion is deliberately one link inside the existing last footer column:
`.foot-grid` is `1.4fr 1fr 1fr 1fr`, so a fifth column would wrap onto an implicit
second row and move the footer layout. Adding a link inside the column does not.

Idempotent: a page that already links to /guides/ (or /en/guides/) is skipped, so a
second run is a no-op. `--check` reports drift without writing.

Exit codes: 0 = all pages as expected, 1 = drift (with --check) or a page whose
footer could not be located (never silently skipped).
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = 'data-ol="guides-footer"'


def pages():
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames
                       if d not in ('.git', 'node_modules', 'assets', '.github')]
        for fn in sorted(filenames):
            if not fn.endswith('.html'):
                continue
            p = os.path.join(dirpath, fn)
            rel = os.path.relpath(p, ROOT).replace(os.sep, '/')
            out.append((rel, p))
    return sorted(out)


def target_for(rel):
    """Language of the page decides which guides index it points at."""
    return '/en/guides/' if rel.startswith('en/') else '/guides/'


def text_for(rel):
    return 'Guides' if rel.startswith('en/') else 'Guides'


def already_linked(html, rel):
    t = target_for(rel)
    other = '/guides/' if t == '/en/guides/' else '/en/guides/'
    return ('href="%s"' % t) in html or ('href="%s"' % other) in html


def last_foot_col(html):
    """Return (start, end) of the last <div class="foot-col"> ... </div> in the footer."""
    footer = re.search(r'<footer\b.*?</footer>', html, re.S)
    if not footer:
        return None
    base = footer.start()
    block = footer.group(0)
    starts = [m.start() for m in re.finditer(r'<div class="foot-col">', block)]
    if not starts:
        return None
    start = starts[-1]
    # find the matching close of that div (no nesting inside foot-col)
    close = block.find('</div>', start)
    if close == -1:
        return None
    return (base + start, base + close)


def link_line(rel):
    t = target_for(rel)
    return '<a href="%s" %s>%s</a>' % (t, MARK, text_for(rel))


def process(rel, path, write):
    html = open(path, encoding='utf-8').read()
    if 'class="foot-grid"' not in html:
        return ('skip-no-footer', rel)
    if already_linked(html, rel):
        return ('ok-already', rel)
    span = last_foot_col(html)
    if span is None:
        return ('FAIL-no-footcol', rel)
    start, end = span
    # indent of the last anchor in the column, so the new line matches the file
    col = html[start:end]
    m = re.findall(r'\n([ \t]+)<a ', col)
    indent = m[-1] if m else '        '
    # insert as a new line immediately above the column's closing </div>,
    # reusing the newline that already precedes it so the blank line and the
    # closing tag stay where the surrounding markup put them
    nl = html.rfind('\n', start, end)
    if nl == -1 or html[nl + 1:end].strip():
        return ('FAIL-no-anchor-newline', rel)
    new = html[:nl + 1] + indent + link_line(rel) + '\n' + html[nl + 1:]
    if write:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(new)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    return ('wired', rel)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='report drift, write nothing')
    args = ap.parse_args()
    res = {}
    for rel, path in pages():
        state, r = process(rel, path, write=not args.check)
        res.setdefault(state, []).append(r)
    for state in sorted(res):
        print('%-18s %d' % (state, len(res[state])))
        if state.startswith('FAIL'):
            for r in res[state]:
                print('   ', r)
    total = sum(len(v) for v in res.values())
    wired = len(res.get('wired', []))
    print('pages=%d wired=%d already=%d skipped_no_footer=%d failed=%d'
          % (total, wired, len(res.get('ok-already', [])),
             len(res.get('skip-no-footer', [])), len(res.get('FAIL-no-footcol', []))))
    if res.get('FAIL-no-footcol'):
        return 1
    if args.check and wired:
        print('STALE: %d page(s) have no guides link yet' % wired)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
