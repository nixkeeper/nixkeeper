"""Capture the browser audit's sample data from a live nixkeeper's data.

Run by hand, from the repository root, when the sample should be renewed
(it reads the network, so the tests never run it):

    nix develop -c python3 -m tests.browser.capture [DATA_URL]

DATA_URL is an instance's data folder, nixkeeper.com's by default (an
every-package instance). It writes tests/browser/sample.json: the index's
own fields, the last weeks of its history, and a few dozen rows, one or
more of each kind the page shows (WANTED), with their Repology entries.
fixture.py writes a data folder from it with the sync's own writer.
"""

import gzip
import json
import os
import sys
import urllib.request

from nixkeeper.datastore import shards
from nixkeeper.naming import shard_of

DATA_URL = "https://nixkeeper.com/data/"
SAMPLE = os.path.join(os.path.dirname(__file__), "sample.json")
# How many shards to read to find the kinds of rows below (of ~500 rows each).
SHARDS_READ = 40
# How many days of history to keep: enough for the trends to draw.
HISTORY_DAYS = 30
# How many of its fixes to keep (the live list is megabytes): enough for the
# overview's recent fixes.
FIXES_KEPT = 20
# Rows always taken, by name: a gaming list's (the team's page), one with
# its own community rule, and a set's.
NAMED = ["wesnoth", "allegro", "rogue", "opentyrian"]


def _has_failed_build(row):
    return any(b.get("status") == "failed" for b in row.get("builds") or [])


# The kinds of rows the page shows, each a test on a row: the capture takes
# the first row of each it finds, beside NAMED.
WANTED = {
    "up to date": lambda r: r.get("nixStatus") == "newest" and not r.get("set"),
    "outdated": lambda r: r.get("nixStatus") == "outdated" and not r.get("set"),
    "outdated with an open PR": lambda r: (
        r.get("nixStatus") == "outdated" and bool(r.get("openPR"))
    ),
    "update failed with a reason": lambda r: (
        bool(r.get("updateFailure"))
        and bool((r.get("update") or {}).get("failedBecause"))
    ),
    "build failed with a cause": lambda r: (
        _has_failed_build(r)
        and any(b.get("failedBecause") for b in r.get("builds") or [])
    ),
    "vulnerable": lambda r: bool(r.get("nixVulnerable")),
    "marked broken": lambda r: bool(r.get("markedBroken")),
    "being removed": lambda r: bool(r.get("dropPR")),
    "archived upstream": lambda r: bool(r.get("archived")),
    "a set's package": lambda r: bool(r.get("set")),
    "unmaintained": lambda r: not r.get("maintainers") and not r.get("teams"),
    "a team's": lambda r: bool(r.get("teams")),
}
# How many of the merge view's PRs to keep (views/merge.json, a file the
# sync keeps for the maintainers' pages): its sampled rows', else the first.
MERGE_KEPT = 10
# What the index keeps of the live one: everything but what the writer works
# out again from the rows (views, counts, the shards).
INDEX_DROPPED = {"format", "packageCount", "shardCount", "views", "counts"}


def _get(url):
    request = urllib.request.Request(
        url, headers={"Accept-Encoding": "gzip", "User-Agent": "nixkeeper-capture"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return json.loads(body)


def capture(data_url=DATA_URL):
    """Read the rows and the index from data_url, and pick the sample.

    Returns:
        {"index", "history", "rows", "entries", "kept"}: what sample.json
        holds (kept: the files the sync keeps as they are, views/merge.json).
    """
    data_url = data_url.rstrip("/") + "/"
    index = _get(data_url + "index.json")
    run, count = index.get("checkedAt"), index["shardCount"]
    wanted_shards = set(range(min(SHARDS_READ, count)))
    wanted_shards |= {shard_of(name, count) for name in NAMED}
    picked, found = {}, set()
    for n in sorted(wanted_shards):
        for row in _get(f"{data_url}rows/{n}.json")["packages"]:
            shards.restored(row, run)
            kinds = {kind for kind, test in WANTED.items() if test(row)}
            if row["name"] in NAMED or kinds - found:
                picked[row["name"]] = row
                found |= kinds
    missing = set(WANTED) - found
    if missing:
        print(f"No row found for: {', '.join(sorted(missing))}", file=sys.stderr)
    history = _get(data_url + "history.json")
    merge = _get(data_url + "views/merge.json")
    names = set(picked)
    prs = [p for p in merge.get("prs") or [] if names & set(p.get("packages") or [])]
    prs = (prs or merge.get("prs") or [])[:MERGE_KEPT]
    rows, entries = [], {}
    for row in sorted(picked.values(), key=lambda r: r["name"]):
        repology = row.pop("repology", None)
        if repology and row.get("dataFile"):
            entries[row["dataFile"]] = repology
        rows.append(row)
    return {
        "index": {k: v for k, v in index.items() if k not in INDEX_DROPPED},
        "history": {
            "points": (history.get("points") or [])[-HISTORY_DAYS:],
            "fixed": (history.get("fixed") or [])[-FIXES_KEPT:],
            "events": history.get("events") or [],
        },
        "rows": rows,
        "entries": entries,
        "kept": {"views/merge.json": {**merge, "prs": prs}},
    }


def main():
    """Write sample.json from the data folder given, or nixkeeper.com's."""
    sample = capture(*sys.argv[1:2])
    with open(SAMPLE, "w") as f:
        json.dump(sample, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"{len(sample['rows'])} rows written to {SAMPLE}")


if __name__ == "__main__":
    main()
