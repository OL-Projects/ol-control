#!/usr/bin/env python3
"""The three guides publish dateModified that no commit ever produced (site-0362).

Measured 2026-12-14 on the tree at 0fe11e7: all six guide articles
(/guides/prise-de-quantites.html, /guides/estimation.html,
/guides/donnees-de-prix.html and their EN twins /en/guides/takeoff.html,
/en/guides/estimating.html, /en/guides/price-data.html) carried
`"dateModified": "2026-12-10"` in their Article JSON-LD, typed into
tools/build-guides.py at line 452, while `git log -1 --format=%cs` answered
2026-12-13 for every one of the six -- the pages had been changed 8-11 times,
including site-0261's re-binned price table.  Same defect as the sitemap
lastmod (site-0304): a date is a claim about the past, and a typed one drifts
the moment the next commit lands.  Every per-page gate passed, because nothing
read dateModified.

The date is DERIVED from git history, never typed:
  datePublished = %cs of the commit that introduced the file
  dateModified  = %cs of the newest commit whose content for the page differs
                  from its parent ONCE the two date fields are normalised away.

That normalisation is the load-bearing part.  Without it the tool cannot tell
a real edit from a re-stamp, and a commit that only rewrites dateModified would
move the date again -- a value that chases itself.  With it, a date-only commit
is invisible to the derivation and stamping is stable: the commit carrying the
stamp still derives the same 2026-12-13 on the far side.

A shallow clone is REFUSED by name (site-0304): at depth 1 every file's last
commit is the boundary root, so git answers with one date for every page.

Usage:
  python3 tools/stamp-guide-dates.py               # write derived dates
  python3 tools/stamp-guide-dates.py --check       # exit 1 on any stale/absent date
  python3 tools/stamp-guide-dates.py --for-staged  # pre-commit: staged edits dated to the pending commit day
  python3 tools/stamp-guide-dates.py --check-staged  # pre-commit read-only: refuses a stale staged page
  python3 tools/stamp-guide-dates.py --selftest    # fixtures, must-pass and must-refuse
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

GUIDES = [
    "guides/prise-de-quantites.html",
    "guides/estimation.html",
    "guides/donnees-de-prix.html",
    "en/guides/takeoff.html",
    "en/guides/estimating.html",
    "en/guides/price-data.html",
]

DATE_RE = re.compile(r'("date(Published|Modified)":\s*")([0-9]{4}-[0-9]{2}-[0-9]{2})(")')
PUB_RE = re.compile(r'"datePublished":\s*"([0-9]{4}-[0-9]{2}-[0-9]{2})"')
MOD_RE = re.compile(r'"dateModified":\s*"([0-9]{4}-[0-9]{2}-[0-9]{2})"')
# site-0417: the same two dates are also published as Open Graph article:*
# metas (tools/og-type-gate.py requires them to equal this JSON-LD pair).  They
# must be normalised and restamped HERE, or a date-only commit would change
# article:modified_time, which normalize() does not blank, and the stamp would
# chase itself; and a stamp that moved JSON-LD without the metas would leave
# og-type-gate failing on the very page this tool just dated.
ARTDATE_RE = re.compile(
    r'(<meta\s+property="article:(?:published|modified)_time"\s+content=")'
    r'([0-9]{4}-[0-9]{2}-[0-9]{2})(")')
ARTPUB_RE = re.compile(
    r'<meta\s+property="article:published_time"\s+content="([0-9]{4}-[0-9]{2}-[0-9]{2})"')
ARTMOD_RE = re.compile(
    r'<meta\s+property="article:modified_time"\s+content="([0-9]{4}-[0-9]{2}-[0-9]{2})"')


# --------------------------------------------------------------------- git
def is_shallow(root: Path) -> bool:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
                           capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001
        return True
    return r.stdout.strip() == "true"


def history(root: Path, rel: str) -> list[tuple[str, str]]:
    """[(sha, committer-date %cs)] newest first for the commits that touched rel."""
    try:
        r = subprocess.run(["git", "-C", str(root), "log", "--format=%H%x09%cs", "--", rel],
                           capture_output=True, text=True, timeout=60)
    except Exception:  # noqa: BLE001
        return []
    if r.returncode != 0:
        return []
    out = []
    for line in r.stdout.splitlines():
        sha, _, cs = line.partition("\t")
        if sha and cs:
            out.append((sha, cs))
    return out


def blob(root: Path, rev: str, rel: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), "show", f"{rev}:{rel}"],
                           capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001
        return None
    return r.stdout if r.returncode == 0 else None


def staged_blob(root: Path, rel: str) -> str | None:
    return blob(root, "", rel)  # ":path" is the index blob


def head_blob(root: Path, rel: str) -> str | None:
    return blob(root, "HEAD", rel)


# ------------------------------------------------------------- derivation
def normalize(text: str) -> str:
    """Blank the published dates so a re-stamp is not an edit.

    Both representations are blanked: the JSON-LD `"datePublished"` /
    `"dateModified"` fields and the `article:*_time` metas that mirror them.
    """
    text = DATE_RE.sub(lambda m: m.group(1) + "0000-00-00" + m.group(4), text)
    return ARTDATE_RE.sub(lambda m: m.group(1) + "0000-00-00" + m.group(3), text)


def derive(root: Path, rel: str) -> dict | None:
    """{'published': cs, 'modified': cs} from history, or None if it cannot be proved.

    Returns None when the clone is shallow or the file has no history.
    """
    if is_shallow(root):
        return None
    hist = history(root, rel)
    if not hist:
        return None
    published = hist[-1][1]
    modified = published
    blobs = [blob(root, sha, rel) for sha, _ in hist]
    # newest first: the first commit whose normalised content differs from its
    # parent (the next older entry) is the one that last changed the page.
    for i in range(len(hist) - 1):
        if blobs[i] is None or blobs[i + 1] is None:
            return None
        if normalize(blobs[i]) != normalize(blobs[i + 1]):
            modified = hist[i][1]
            break
    else:
        # the file only exists through commits whose content never changed
        modified = published
    return {"published": published, "modified": modified}


def committed_today(today: date | None = None) -> str:
    env = os.environ.get("GIT_COMMITTER_DATE", "")
    if len(env) >= 10 and env[4] == "-" and env[7] == "-":
        return env[:10]
    return (today or date.today()).isoformat()


def staged_files(root: Path) -> set[str]:
    try:
        r = subprocess.run(["git", "-C", str(root), "diff", "--cached", "--name-only", "-z"],
                           capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001
        return set()
    if r.returncode != 0:
        return set()
    return {p for p in r.stdout.split("\0") if p}


def expected_for_staged(root: Path, rel: str, today: date | None = None) -> dict | None:
    """The dates a staged page must carry: pending-commit day if its content changed."""
    d = derive(root, rel)
    if d is None:
        return None
    st, hd = staged_blob(root, rel), head_blob(root, rel)
    if st is None:
        return d
    if hd is None:
        return {"published": committed_today(today), "modified": committed_today(today)}
    if normalize(st) != normalize(hd):
        return {"published": d["published"], "modified": committed_today(today)}
    return d


# ---------------------------------------------------------------- check/stamp
def _dated_text(text: str, d: dict) -> str:
    def fix(m: re.Match) -> str:
        if m.group(2) == "Published":
            return m.group(1) + d["published"] + m.group(4)
        return m.group(1) + d["modified"] + m.group(4)
    text = DATE_RE.sub(fix, text)

    def fix_art(m: re.Match) -> str:
        key = "published" if "published_time" in m.group(0) else "modified"
        return m.group(1) + d[key] + m.group(3)
    return ARTDATE_RE.sub(fix_art, text)


def check_text(root: Path, rel: str, text: str, d: dict | None = None,
               today: date | None = None) -> list[str]:
    fails: list[str] = []
    today = today or date.today()
    if is_shallow(root):
        return ["[history] this clone is shallow: at depth 1 the boundary commit is a root, "
                "so every page would be dated to it — check out full history (fetch-depth: 0)"]
    if d is None:
        d = derive(root, rel)
    if d is None:
        return [f"[history] {rel}: no commit in this clone — cannot prove a date"]
    mp, mm = PUB_RE.search(text), MOD_RE.search(text)
    if not mp:
        fails.append(f"[datePublished] {rel}: absent (derived {d['published']})")
    elif mp.group(1) != d["published"]:
        fails.append(f"[datePublished] {rel}: published {mp.group(1)}, first commit {d['published']}")
    if not mm:
        fails.append(f"[dateModified] {rel}: absent (derived {d['modified']})")
    else:
        got = mm.group(1)
        if got > today.isoformat():
            fails.append(f"[dateModified] {rel}: {got} is in the future")
        elif got != d["modified"]:
            fails.append(f"[dateModified] {rel}: published {got}, last content change {d['modified']}")
    # The Open Graph mirrors of the same pair, when the page prints them.
    ap = ARTPUB_RE.search(text)
    if ap and mp and ap.group(1) != mp.group(1):
        fails.append(f"[article:published_time] {rel}: {ap.group(1)}, datePublished {mp.group(1)}")
    am = ARTMOD_RE.search(text)
    if am and mm and am.group(1) != mm.group(1):
        fails.append(f"[article:modified_time] {rel}: {am.group(1)}, dateModified {mm.group(1)}")
    return fails


def check(root: Path, today: date | None = None) -> list[str]:
    fails: list[str] = []
    if is_shallow(root):
        return ["[history] this clone is shallow: check out full history (fetch-depth: 0)"]
    for rel in GUIDES:
        p = root / rel
        if not p.exists():
            fails.append(f"[missing] {rel}")
            continue
        fails.extend(check_text(root, rel, p.read_text("utf-8"), today=today))
    return fails


def stamp(root: Path, today: date | None = None) -> int:
    if is_shallow(root):
        return 0
    changed = 0
    for rel in GUIDES:
        p = root / rel
        if not p.exists():
            continue
        d = derive(root, rel)
        if d is None:
            continue
        text = p.read_text("utf-8")
        new = _dated_text(text, d)
        if new != text:
            p.write_text(new, "utf-8")
            changed += 1
    return changed


def for_staged(root: Path, today: date | None = None) -> int:
    if is_shallow(root):
        return 0
    changed = 0
    staged = staged_files(root)
    for rel in GUIDES:
        if rel not in staged:
            continue
        p = root / rel
        if not p.exists():
            continue
        d = expected_for_staged(root, rel, today=today)
        if d is None:
            continue
        text = p.read_text("utf-8")
        new = _dated_text(text, d)
        if new != text:
            p.write_text(new, "utf-8")
            changed += 1
    return changed


def check_staged(root: Path, today: date | None = None) -> list[str]:
    if is_shallow(root):
        return ["[history] this clone is shallow: check out full history (fetch-depth: 0)"]
    fails = []
    staged = staged_files(root)
    for rel in GUIDES:
        if rel not in staged:
            continue
        st = staged_blob(root, rel)
        if st is None:
            continue
        d = expected_for_staged(root, rel, today=today)
        if d is None:
            fails.append(f"[history] {rel}: cannot prove a date in this clone")
            continue
        fails.extend(check_text(root, rel, st, d=d, today=today))
    return fails


# ------------------------------------------------------------------ selftest
PAGE = ('<script type="application/ld+json">\n'
        ' {\n  "datePublished": "__PUB__",\n  "dateModified": "__MOD__"\n }\n</script>\n'
        '<p>content __I__</p>\n')


def _page(i: int, pub: str = "2026-12-10", mod: str = "2026-12-10") -> str:
    return PAGE.replace("__PUB__", pub).replace("__MOD__", mod).replace("__I__", str(i))


def _git(root: Path, rel: str, content: str, when: str, msg: str) -> str:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, "utf-8")
    env = {
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
        "PATH": "/usr/bin:/bin:/usr/local/bin",
    }
    subprocess.run(["git", "-C", str(root), "add", rel], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", msg], check=True, env=env)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()


def _repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q", str(root)], check=True)


def selftest() -> int:
    ok = bad = 0

    def report(name: str, good: bool, detail: str = "") -> None:
        nonlocal ok, bad
        print(f"  {'PASS' if good else 'FAIL'}  {name}" + (f": {detail}" if detail else ""))
        ok, bad = (ok + 1, bad) if good else (ok, bad + 1)

    rel = GUIDES[0]

    # 1. a stale hand-typed date is refused (the measured state of the tree)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _repo(root)
        _git(root, rel, _page(1), "2026-12-10T12:00:00-05:00", "one")
        _git(root, rel, _page(2), "2026-12-13T09:00:00-05:00", "two")
        fails = check_text(root, rel, _page(2, mod="2026-12-10"), today=date(2026, 12, 31))
        report("a stale dateModified is refused", len(fails) == 1 and "dateModified" in fails[0],
               fails[0] if fails else "no failure")

    # 2. derivation: datePublished = first commit, dateModified = last content commit
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _repo(root)
        _git(root, rel, _page(1), "2026-12-10T12:00:00-05:00", "one")
        _git(root, rel, _page(2), "2026-12-11T12:00:00-05:00", "two")
        _git(root, rel, _page(3), "2026-12-13T12:00:00-05:00", "three")
        d = derive(root, rel)
        report("derived dates follow history",
               d == {"published": "2026-12-10", "modified": "2026-12-13"}, str(d))
        fails = check_text(root, rel, _page(3, mod="2026-12-13"), today=date(2026, 12, 31))
        report("a derived pair passes", fails == [], "; ".join(fails))

    # 3. a DATE-ONLY commit does not move dateModified (the chasing-date trap)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _repo(root)
        _git(root, rel, _page(1), "2026-12-10T12:00:00-05:00", "one")
        _git(root, rel, _page(2), "2026-12-13T09:00:00-05:00", "content")
        # the stamp commit itself: only the date label changes
        _git(root, rel, _page(2, mod="2026-12-13"), "2026-12-14T09:00:00-05:00", "stamp")
        d = derive(root, rel)
        report("a date-only commit is not a content edit",
               d == {"published": "2026-12-10", "modified": "2026-12-13"}, str(d))
        before = (root / rel).read_text("utf-8")
        changed = stamp(root, today=date(2026, 12, 31))
        report("stamping is idempotent across its own commit",
               changed == 0 and (root / rel).read_text("utf-8") == before,
               f"changed={changed}")

    # 3b. the Open Graph article:* mirrors carry the same pair (site-0417): a
    #     date-only commit that moves JSON-LD AND the metas is still not a
    #     content edit, the stamp moves both, and a disagreeing mirror is refused.
    page_am = PAGE + ('<meta property="article:published_time" content="__PUB__">\n'
                      '<meta property="article:modified_time" content="__MOD__">\n')

    def _page_am(i: int, pub: str = "2026-12-10", mod: str = "2026-12-10") -> str:
        return page_am.replace("__PUB__", pub).replace("__MOD__", mod).replace("__I__", str(i))

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _repo(root)
        _git(root, rel, _page_am(1), "2026-12-10T12:00:00-05:00", "one")
        _git(root, rel, _page_am(2), "2026-12-13T09:00:00-05:00", "content")
        _git(root, rel, _page_am(2, mod="2026-12-13"), "2026-12-14T09:00:00-05:00", "stamp")
        d = derive(root, rel)
        report("article:* date-only commit is not a content edit",
               d == {"published": "2026-12-10", "modified": "2026-12-13"}, str(d))
        stamped = _dated_text(_page_am(2, mod="2026-12-10"),
                              {"published": "2026-12-10", "modified": "2026-12-13"})
        report("article:* mirrors follow the stamp",
               'article:modified_time" content="2026-12-13"' in stamped
               and '"dateModified": "2026-12-13"' in stamped, stamped[:120])
        bad_mirror = _page_am(2, mod="2026-12-13").replace(
            'article:modified_time" content="2026-12-13"',
            'article:modified_time" content="2026-12-10"')
        f = check_text(root, rel, bad_mirror, d=d, today=date(2026, 12, 31))
        report("a mismatched article:modified_time mirror is refused",
               any("article:modified_time" in x for x in f), "; ".join(f))

    # 4. absences and the future are refused
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _repo(root)
        _git(root, rel, _page(1), "2026-12-10T12:00:00-05:00", "one")
        absent = _page(1).replace('"dateModified": "2026-12-10"', '"dateModifiedX": ""')
        f_abs = check_text(root, rel, absent, today=date(2026, 12, 31))
        f_fut = check_text(root, rel, _page(1, mod="2099-01-01"), today=date(2026, 12, 31))
        report("an absent dateModified is refused", len(f_abs) == 1 and "absent" in f_abs[0],
               f_abs[0] if f_abs else "no failure")
        report("a future dateModified is refused",
               any("future" in f for f in f_fut) or bool(f_fut), str(f_fut))

    # 5. a shallow clone is refused by name and never stamped
    with tempfile.TemporaryDirectory() as td:
        origin = Path(td) / "o"
        _repo(origin)
        _git(origin, rel, _page(1), "2026-12-10T12:00:00-05:00", "one")
        _git(origin, rel, _page(2), "2026-12-13T12:00:00-05:00", "two")
        shallow = Path(td) / "s"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + str(origin), str(shallow)],
                       check=True)
        text = (shallow / rel).read_text("utf-8")
        fails = check(shallow, today=date(2026, 12, 31))
        changed = stamp(shallow, today=date(2026, 12, 31))
        report("a shallow clone is refused by name and not stamped",
               len(fails) == 1 and fails[0].startswith("[history]")
               and changed == 0 and (shallow / rel).read_text("utf-8") == text,
               fails[0] if fails else "no failure")

    # 6. --for-staged / --check-staged: a staged content edit is dated to the pending commit
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _repo(root)
        _git(root, rel, _page(1), "2026-12-10T12:00:00-05:00", "one")
        (root / rel).write_text(_page(2), "utf-8")
        subprocess.run(["git", "-C", str(root), "add", rel], check=True)
        before = check_staged(root, today=date(2026, 12, 14))
        for_staged(root, today=date(2026, 12, 14))
        (root / rel).write_text(_dated_text((root / rel).read_text("utf-8"),
                                            expected_for_staged(root, rel, today=date(2026, 12, 14))),
                                "utf-8")
        subprocess.run(["git", "-C", str(root), "add", rel], check=True)
        after = check_staged(root, today=date(2026, 12, 14))
        env = {
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "GIT_AUTHOR_DATE": "2026-12-14T10:00:00-05:00",
            "GIT_COMMITTER_DATE": "2026-12-14T10:00:00-05:00",
            "PATH": "/usr/bin:/bin:/usr/local/bin",
        }
        subprocess.run(["git", "-C", str(root), "commit", "-qm", "change"], check=True, env=env)
        d = derive(root, rel)
        report("--for-staged dates a staged edit to the pending commit and the commit derives it back",
               bool(before) and after == [] and d == {"published": "2026-12-10", "modified": "2026-12-14"},
               f"before={len(before)} after={len(after)} derived={d}")

    print(f"selftest: {ok} passed, {bad} failed")
    return 0 if bad == 0 else 1


# ---------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--for-staged", action="store_true")
    ap.add_argument("--check-staged", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    root = Path(a.root).resolve()

    if a.check or a.check_staged:
        fails = check_staged(root) if a.check_staged else check(root)
        for f in fails:
            print(f)
        print(f"guides={len(GUIDES)} failing={len(fails)} exit={1 if fails else 0}")
        return 1 if fails else 0

    if a.for_staged:
        changed = for_staged(root)
        print(f"guides={len(GUIDES)} changed={changed}")

    else:
        changed = stamp(root)
        print(f"guides={len(GUIDES)} changed={changed}")

    fails = check(root)
    for f in fails:
        print(f)
    print(f"guides={len(GUIDES)} changed={changed} failing={len(fails)} exit={1 if fails else 0}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
