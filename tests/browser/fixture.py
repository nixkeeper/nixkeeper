"""Write the browser audit's data folder from the sample, offline.

The rows, the index's own fields and the history come from sample.json
(capture.py takes them from a live nixkeeper's data); the folder is written
by the sync's own writer, datastore.write, so the files the page reads
(views, names, facets, maintainers, the shards) are built as a sync builds
them, and change with it.

    python3 -m tests.browser.fixture OUT_DIR
"""

import json
import os
import sys

from nixkeeper import datastore

SAMPLE = os.path.join(os.path.dirname(__file__), "sample.json")


def load(path=SAMPLE):
    """Return the sample: {"index", "history", "rows", "entries", "kept"}."""
    with open(path) as f:
        return json.load(f)


def write(out_dir, sample=None):
    """Write the data folder of sample (sample.json's by default) to out_dir."""
    sample = sample or load()
    history = sample["history"]
    datastore.write(
        {**sample["index"], "packages": sample["rows"]},
        sample["entries"],
        os.path.abspath(out_dir),
        history=history["points"],
        fixed=history["fixed"],
        events=history["events"],
        kept=sample.get("kept"),
    )


if __name__ == "__main__":
    write(sys.argv[1])
