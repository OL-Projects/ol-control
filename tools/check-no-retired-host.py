#!/usr/bin/env python3
"""Gate: the singular surface may not cite the retired host services.olcontrol.com.

Measured root cause (site-0144, 2026-12-11): the redirect map forwards visitors OFF the retired
host, but nothing stopped our own pages and machine-readable sheets from pointing BACK at it.
Measured that day on the live apex:

  assets/services/capability.json  8 of 8 URL values named services.olcontrol.com
  /ol-services/capability.json     404  — yet both agent.html pages told other agents to GET it
  capability.json #start           the anchor does not exist at its own destination
  tender builder canonical         every future tender issue stamped the retired host as its home

A retired host is a one-way door. Citing it re-leaks authority to it and costs a redirect hop on
every single buyer click. This check makes that a failed build, not a slow drift.

  python3 tools/check-no-retired-host.py            # exit 1 if any served file cites the host
  python3 tools/check-no-retired-host.py --quiet
"""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.dirname(ROOT) if os.path.basename(ROOT) == "tools" else ROOT
RETIRED = "services.olcontrol.com"

# A CITATION is something a reader, crawler or agent will FOLLOW: the host with a scheme, or the
# host with a path. Bare prose that merely NAMES the old host ("this page is a port of the old
# services.olcontrol.com page") is history, not a link, and is allowed — deleting the honest
# record of a migration to satisfy a linter would be the linter lying about the site.
CITATION = re.compile(r"(?:https?://|//)" + re.escape(RETIRED) + r"(?=[/\"'<\s]|$)"
                      r"|" + re.escape(RETIRED) + r"/")

# Text types that can carry a citation a reader, crawler or agent will follow.
EXTS = {".html", ".json", ".xml", ".txt", ".js", ".py", ".webmanifest"}
SKIP_DIRS = {".git", ".github", "node_modules"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    hits = []
    checked = 0
    for dirpath, dirnames, filenames in os.walk(SITE):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if os.path.splitext(name)[1] not in EXTS:
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, SITE)
            # this gate is allowed to name the host; it is the thing that forbids it.
            if rel.endswith("check-no-retired-host.py"):
                continue
            checked += 1
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if CITATION.search(line):
                    hits.append((rel, i, line.strip()[:120]))

    if not a.quiet:
        print(f"checked {checked} served text files for a citation of {RETIRED}")
        for rel, i, line in hits:
            print(f"  FAIL {rel}:{i}  {line}")
    print(f'{{"checked": {checked}, "citations": {len(hits)}}}')
    return 0 if not hits else 1


if __name__ == "__main__":
    sys.exit(main())
