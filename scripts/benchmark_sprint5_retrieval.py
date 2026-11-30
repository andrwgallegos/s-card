"""Compare warm bundled retrieval on the release and a tenfold row fixture."""
from copy import copy
import json
import platform
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.rag import public_explorer as explorer

TOPICS = ("Show public messages that advertise ringtones.", "Show public messages that offer prizes.",
          "Show public messages about arranging a meeting.")


def measure(rows):
    explorer.corpus_index.cache_clear()
    with patch.object(explorer, "prepared_message_chunks", return_value=rows):
        start = perf_counter()
        explorer.corpus_index()
        build = perf_counter() - start
        for question in TOPICS:
            assert explorer.bundled_search(question, 3)
        times = []
        for _ in range(10):
            for question in TOPICS:
                start = perf_counter()
                assert len(explorer.bundled_search(question, 3)) == 3
                times.append((perf_counter() - start) * 1_000)
    return {"rows": len(rows), "index_build_ms": round(build * 1_000, 2),
            "requests": len(times), "median_search_ms": round(median(times), 3),
            "p95_search_ms": round(sorted(times)[28], 3)}


if __name__ == "__main__":
    public_rows = explorer.corpus_index()[0]
    expanded = list(public_rows)
    for replica in range(1, 10):
        for original in public_rows:
            row = copy(original)
            row["message_id"] = f"{replica}-{row['message_id']}"
            row["chunk_id"] = f"{replica}-{row['chunk_id']}"
            expanded.append(row)
    print(json.dumps({"python": platform.python_version(), "platform": platform.system(),
                      "scope": "One local Python process, 30 sequential warm keyword searches per condition. In-memory ranking only. The 10x fixture repeats the release with distinct test identifiers; it adds no independent evidence of accuracy.",
                      "topics": TOPICS, "release": measure(public_rows), "tenfold_fixture": measure(expanded)}, indent=2))
