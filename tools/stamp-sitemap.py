#!/usr/bin/env python3
"""Sitemap <lastmod> must be derived from the commit that last changed each page.

Why this exists (site-0304, measured 2026-12-13): every one of the 68 sitemap
URLs carried a hand-typed `2026-12-10`, while 67 of those documents had been
committed on `2026-12-12` -- including every one whose title and description was
rewritten in that deploy.  Nothing failed, because no gate read `lastmod`: the
hreflang audit checks titles, descriptions, canonicals and clusters, and the
sitemap was only ever parsed for `<loc>`.

`lastmod` is the one freshness signal a crawler takes from us.  Google's own
guidance is conditional -- it is used *when it is consistently and verifiably
accurate*, and ignored for the whole site when it is not.  A typed date is a
claim about the past that drifts the moment the next commit lands, so 67/68
wrong is not a typo: it is a signal we publish and then never maintain.  Same
shape as the proof-page stamp (site-0293) and the status page (site-0299): a
page that publishes a time must derive it from the thing that happened.

The date is DERIVED, never typed: `git log -1 --format=%cs -- <path>` for the
document a `<loc>` points at.  `%cs` is the committer date in the commit's own
timezone, so it is byte-identical on any machine that has the history.

Usage:
  python3 tools/stamp-sitemap.py              # rewrite lastmod from history
  python3 tools/stamp-sitemap.py --for-staged # pre-commit: staged pages dated today
  python3 tools/stamp-sitemap.py --check      # exit 1 if any row is stale/absent
  python3 tools/stamp-sitemap.py --selftest   # 5 cases, 2 must pass, 3 refused

--for-staged exists because a page's lastmod is the date of the commit that will
change it, which does not exist yet while the commit is being prepared: measured
2026-12-14, 67796da changed four status/proof pages and the next clean tree failed
`--check` with rows=70 failing=4 (CI masked it by re-deriving at deploy).  Before
the commit, plain stamping writes the PREVIOUS date and the drift comes back with
the commit; --for-staged dates every staged sitemap page to the commit's own day,
so the commit carries a sitemap that passes --check the moment it lands.

A missing history is a REFUSAL, not a pass: a shallow clone cannot prove a date,
and a gate that errs open is worse than no gate (site-0299).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

APEX = "https://olcontrol.com"
BLOCK = re.compile(r"<url>(.*?)</url>", re.S)
LOC = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.S)
LASTMOD = re.compile(r"<lastmod>\s*(.*?)\s*</lastmod>", re.S)


def url_to_rel(url: str) -> str | None:
    """https://olcontrol.com/en/foo.html -> en/foo.html ; the apex -> index.html"""
    if not url.startswith(APEX):
        return None
    path = url[len(APEX):].split("#", 1)[0].split("?", 1)[0]
    if path in ("", "/"):
        return "index.html"
    if path.endswith("/"):
        return path.lstrip("/") + "index.html"
    return path.lstrip("/")


def commit_date(root: Path, rel: str) -> str | None:
    """The committer date (%cs) of the last commit that touched `rel`, or None."""
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%cs", "--", rel],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:  # noqa: BLE001
        return None
    out = r.stdout.strip()
    if r.returncode != 0 or not out:
        return None
    return out


def is_shallow(root: Path) -> bool:
    """True when this clone has grafted history.

    Measured 2026-12-13, and it is why this function exists: in a depth-1 clone
    the boundary commit is a ROOT, so `git log -1 -- <page>` answers for EVERY
    page with that commit's date.  The first version of this tool therefore did
    not refuse a shallow clone -- it quietly re-dated the whole sitemap to one
    commit, a plausible wrong answer that passes whenever the published dates
    happen to match.  A clone that cannot walk history must be told apart from
    one that can, before any date is derived from it.
    """
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:  # noqa: BLE001
        return True
    return r.stdout.strip() == "true"


def staged_files(root: Path) -> set[str]:
    """Paths with staged changes (what the pending commit is about to change)."""
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "diff", "--cached", "--name-only", "-z"],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:  # noqa: BLE001
        return set()
    if r.returncode != 0:
        return set()
    return {p for p in r.stdout.split("\0") if p}


def committed_today(today: date | None = None) -> str:
    """The date the pending commit will carry: GIT_COMMITTER_DATE if set, else local today."""
    import os
    env = os.environ.get("GIT_COMMITTER_DATE", "")
    if len(env) >= 10 and env[4] == "-" and env[7] == "-":
        return env[:10]
    return (today or date.today()).isoformat()


def rows(text: str) -> list[tuple[str, str | None]]:
    out = []
    for block in BLOCK.findall(text):
        m = LOC.search(block)
        if not m:
            continue
        lm = LASTMOD.search(block)
        out.append((m.group(1).strip(), lm.group(1).strip() if lm else None))
    return out


def check(root: Path, text: str, today: date | None = None,
          staged: set[str] | None = None) -> list[str]:
    fails: list[str] = []
    today = today or date.today()
    if is_shallow(root):
        return ["[history] this clone is shallow: a depth-1 boundary commit is a root, so "
                "every page would be dated to it — check out full history (fetch-depth: 0)"]
    for loc, lm in rows(text):
        rel = url_to_rel(loc)
        if rel is None:
            fails.append(f"[loc] not an apex URL: {loc}")
            continue
        if not (root / rel).exists():
            fails.append(f"[loc] {loc} has no local document {rel}")
            continue
        if staged and rel in staged:
            # The pending commit is what will change this page; its date is the
            # committer date of that commit, not of the one in history yet.
            have = committed_today(today)
        else:
            have = commit_date(root, rel)
        if have is None:
            # A shallow clone produces exactly this.  A date we cannot derive is
            # not a date we may publish.
            fails.append(f"[history] {rel}: no commit in this clone — cannot prove lastmod")
            continue
        if lm is None:
            fails.append(f"[lastmod] {rel}: absent (derived {have})")
            continue
        if lm != have:
            fails.append(f"[lastmod] {rel}: published {lm}, last commit {have}")
        elif lm > today.isoformat():
            fails.append(f"[lastmod] {rel}: {lm} is in the future")
    return fails


def stamp(root: Path, text: str, staged: set[str] | None = None,
          today: date | None = None) -> tuple[str, int]:
    """Rewrite every <lastmod> in place.  Idempotent.  Returns (text, changed).

    Refuses to touch the file at all in a shallow clone: writing there would bake
    one boundary commit's date into every row.  With `staged`, a page with staged
    changes is dated to the pending commit's own day (see --for-staged).
    """
    if is_shallow(root):
        return text, 0
    changed = 0

    def fix(m: re.Match) -> str:
        nonlocal changed
        block = m.group(1)
        lm = LOC.search(block)
        if not lm:
            return m.group(0)
        rel = url_to_rel(lm.group(1).strip())
        if rel is None or not (root / rel).exists():
            return m.group(0)
        if staged and rel in staged:
            have = committed_today(today)
        else:
            have = commit_date(root, rel)
        if have is None:
            return m.group(0)
        cur = LASTMOD.search(block)
        if cur is not None:
            if cur.group(1).strip() == have:
                return m.group(0)
            new_block = block[: cur.start()] + f"<lastmod>{have}</lastmod>" + block[cur.end():]
        else:
            new_block = block[: lm.end()] + f"<lastmod>{have}</lastmod>" + block[lm.end():]
        changed += 1
        return "<url>" + new_block + "</url>"

    return BLOCK.sub(fix, text), changed


# ------------------------------------------------------------------ selftest
def _git_repo(tmp: Path, files: dict[str, tuple[str, str]]) -> None:
    """files: {relpath: (content, GIT_COMMITTER_DATE)}"""
    subprocess.run(["git", "init", "-q", str(tmp)], check=True)
    for rel, (content, when) in files.items():
        p = tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, "utf-8")
        env = {
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
            "PATH": "/usr/bin:/bin:/usr/local/bin",
        }
        subprocess.run(["git", "-C", str(tmp), "add", rel], check=True, env=env)
        subprocess.run(["git", "-C", str(tmp), "commit", "-qm", rel], check=True, env=env)


def _sitemap(*rows_in: tuple[str, str | None]) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, lm in rows_in:
        out.append(f"  <url><loc>{loc}</loc>"
                   + (f"<lastmod>{lm}</lastmod>" if lm else "") + "</url>")
    out.append("</urlset>")
    return "\n".join(out) + "\n"


def selftest() -> int:
    ok = bad = 0

    def case(name: str, build, expect_fail: bool, stamp_too: bool = False):
        nonlocal ok, bad
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            text = build(root)
            if stamp_too:
                text, _ = stamp(root, text)
            fails = check(root, text, today=date(2026, 12, 31))
            good = bool(fails) == expect_fail
            print(f"  {'PASS' if good else 'FAIL'}  {name}: {len(fails)} failing"
                  + (f" — {fails[0]}" if fails else ""))
            ok, bad = (ok + 1, bad) if good else (ok, bad + 1)

    def fresh(root: Path):
        _git_repo(root, {"index.html": ("<html></html>", "2026-12-10T12:00:00-05:00")})
        return _sitemap((APEX + "/", "2026-12-10"))

    def stale(root: Path):
        _git_repo(root, {"index.html": ("<html></html>", "2026-12-12T09:00:00-05:00")})
        return _sitemap((APEX + "/", "2026-12-10"))

    def no_history(root: Path):
        _git_repo(root, {"index.html": ("<html></html>", "2026-12-10T12:00:00-05:00")})
        (root / "untracked.html").write_text("<html></html>", "utf-8")
        return _sitemap((APEX + "/", "2026-12-10"), (APEX + "/untracked.html", "2026-12-10"))

    def future(root: Path):
        _git_repo(root, {"index.html": ("<html></html>", "2026-12-10T12:00:00-05:00")})
        return _sitemap((APEX + "/", "2099-01-01"))

    def absent(root: Path):
        _git_repo(root, {"index.html": ("<html></html>", "2026-12-10T12:00:00-05:00")})
        return _sitemap((APEX + "/", None))

    print("selftest:")
    case("a derived lastmod passes", fresh, expect_fail=False)
    case("a hand-typed stale lastmod is refused", stale, expect_fail=True)
    case("a page with no history is refused, not assumed", no_history, expect_fail=True)
    case("a future lastmod is refused", future, expect_fail=True)
    case("an absent lastmod is refused", absent, expect_fail=True, stamp_too=False)

    # A shallow clone is the trap this gate was born into: at depth 1 the boundary
    # commit is a root, so git answers for EVERY page with that one date.  It must
    # be refused by name, not dated.
    with tempfile.TemporaryDirectory() as td:
        origin = Path(td) / "o"
        _git_repo(origin, {"index.html": ("<html></html>", "2026-12-10T12:00:00-05:00")})
        shallow = Path(td) / "s"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + str(origin), str(shallow)],
                       check=True)
        text = _sitemap((APEX + "/", "2026-12-10"))
        fails = check(shallow, text, today=date(2026, 12, 31))
        stamped, changed = stamp(shallow, text)
        good = (len(fails) == 1 and fails[0].startswith("[history]")
                and changed == 0 and stamped == text)
        print(f"  {'PASS' if good else 'FAIL'}  a shallow clone is refused by name and not stamped: "
              f"{len(fails)} failing — {fails[0][:70] if fails else 'none'}")
        ok, bad = (ok + 1, bad) if good else (ok, bad + 1)

    # pre-commit mode: the page changed by the pending commit must be dated to THAT
    # commit's day, or the commit's own tree fails --check the moment it lands
    # (measured: 67796da -> rows=70 failing=4 on the next clean tree).
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _git_repo(root, {"index.html": ("<html></html>", "2026-12-10T12:00:00-05:00")})
        text = _sitemap((APEX + "/", "2026-12-10"))
        (root / "index.html").write_text("<html>changed</html>", "utf-8")
        subprocess.run(["git", "-C", str(root), "add", "index.html"], check=True)
        staged = staged_files(root)
        new, changed = stamp(root, text, staged=staged, today=date(2026, 12, 14))
        old_way, _ = stamp(root, text)  # plain stamp before the commit = previous date, drift returns
        env = {
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "GIT_AUTHOR_DATE": "2026-12-14T10:00:00-05:00",
            "GIT_COMMITTER_DATE": "2026-12-14T10:00:00-05:00",
            "PATH": "/usr/bin:/bin:/usr/local/bin",
        }
        subprocess.run(["git", "-C", str(root), "commit", "-qm", "change"], check=True, env=env)
        after = check(root, new, today=date(2026, 12, 31))
        good = (changed == 1 and "<lastmod>2026-12-14</lastmod>" in new
                and after == [] and "<lastmod>2026-12-10</lastmod>" in old_way)
        print(f"  {'PASS' if good else 'FAIL'}  --for-staged dates the staged page to the pending commit "
              f"and the commit's own tree passes: changed={changed} failing_after={len(after)}")
        ok, bad = (ok + 1, bad) if good else (ok, bad + 1)

    # and the fix itself: stamping the stale case must make it pass, twice (idempotent)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        text = stale(root)
        once, changed1 = stamp(root, text)
        twice, changed2 = stamp(root, once)
        good = bool(check(root, once, today=date(2026, 12, 31))) is False and changed1 == 1 \
            and changed2 == 0 and once == twice
        print(f"  {'PASS' if good else 'FAIL'}  stamping fixes the row and is idempotent: "
              f"changed={changed1}/{changed2} stable={once == twice}")
        ok, bad = (ok + 1, bad) if good else (ok, bad + 1)
    print(f"selftest: {ok} passed, {bad} failed")
    return 0 if bad == 0 else 1


# ---------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--check-staged", action="store_true",
                    help="read-only check for a pre-commit hook: staged pages must be dated today")
    ap.add_argument("--for-staged", action="store_true",
                    help="pre-commit: date every staged sitemap page to the pending commit's day")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    root = Path(a.root).resolve()
    sm = root / "sitemap.xml"
    if not sm.exists():
        print(f"[sitemap] {sm} does not exist")
        return 1
    text = sm.read_text("utf-8")

    if a.check or a.check_staged:
        fails = check(root, text, staged=staged_files(root) if a.check_staged else None)
        for f in fails:
            print(f)
        n = len(rows(text))
        print(f"rows={n} failing={len(fails)} exit={1 if fails else 0}")
        return 1 if fails else 0

    staged = staged_files(root) if a.for_staged else None
    new, changed = stamp(root, text, staged=staged)
    if changed:
        sm.write_text(new, "utf-8")
    print(f"rows={len(rows(new))} changed={changed}")
    fails = check(root, new, staged=staged)
    for f in fails:
        print(f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
