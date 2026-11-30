"""Prepare an independent, contact-masked ExAIS SMS evaluation file outside Git.

Usage:
    python evaluation/prepare_exais.py --sources /path/to/inputs --output /tmp/exais.csv
    python evaluation/character_exais.py --help

Use ExAIS_SMS Spam Dataset.zip from AbayomiAlli/SMS-Spam-Dataset at commit
228408132fe5ab4edd884e8111c693bc1eabe385 as exais.zip. Inputs also include
the pinned Mishra, IMC and NUS releases used to screen training overlap.

The authors document SMS spam detection as the purpose of the collection and
participant consent. Their repository does not give a separate redistribution
license. Do not distribute its raw messages or contacts with the aggregate
evaluation. The 20 donors came from one Nigerian university community. Their
2010–2016 messages and their ham/spam labels describe that sample.

References: https://github.com/AbayomiAlli/SMS-Spam-Dataset
Onashoga, Abayomi-Alli, Sodiya & Ojo, 2015, doi:10.1080/19393555.2015.1078017.
"""
import argparse
import csv
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
from nus_source import iter_nus_sent, mask_public_body
from transfer_data import SOURCES, checked, families, original_rows, template

EXAIS_SHA = "5911f5bb8ec6a6bf29068de1a44f27cad660d2334a446f2e3cf11220d8bdf222"


def project_keys(directory):
    """Screen all eligible source messages, including NUS rows outside its training cap."""
    blocked = {template(row["text"]) for row in original_rows()}
    for source in ("mishra", "imc"):
        name, checksum = SOURCES[source]
        with checked(directory / name, checksum).open(encoding="utf-8-sig", newline="") as source_file:
            for row in csv.DictReader(source_file):
                # Include IMC source and translation, irrespective of language/label.
                values = [row["TEXT"]] if source == "mishra" else [row["text"], row["translation"]]
                for value in values:
                    if value:
                        blocked.add(template(value))
                        blocked.add(template(mask_public_body(value)))
    blocked.update(template(text) for text in iter_nus_sent(directory))
    blocked.discard("")
    return blocked


def prepare(directory, output):
    source = checked(directory / "exais.zip", EXAIS_SHA)
    labels = defaultdict(set)
    examples = {}
    years = Counter()
    raw_count = 0
    labeled_count = 0
    with ZipFile(source) as archive:
        for name in sorted(archive.namelist()):
            if not name.lower().endswith(".csv"):
                continue
            with io.TextIOWrapper(archive.open(name), encoding="utf-8-sig", newline="") as stream:
                for row in csv.reader(stream):
                    raw_count += 1
                    label = row[6].strip().lower()
                    if label not in {"ham", "spam"}:
                        raise ValueError(f"Unknown source label in {name}")
                    # The release splits some message bodies across trailing columns.
                    # Columns 0–6 contain device/communication metadata and the label.
                    text = mask_public_body(",".join(row[7:]).rstrip(" ,"))
                    key = template(text)
                    if not key:
                        continue
                    labels[key].add(label)
                    if key not in examples or text < examples[key]:
                        examples[key] = text
                    labeled_count += 1
                    year = re.search(r"\b(20\d{2})\b", row[4])
                    years[year.group(1) if year else "unknown"] += 1
    blocked = project_keys(directory)
    groups = families(set(labels) | blocked)
    blocked_groups = {groups[key] for key in blocked}
    contaminated = {key for key in labels if groups[key] in blocked_groups}
    ambiguous = {key for key in labels if len(labels[key]) > 1}
    blocked_conflicts = {groups[key] for key in ambiguous}
    # Keep one non-empty representative per normalized message, exclude directly
    # conflicting keys and linked mixed-label template families as well.
    family_labels = defaultdict(set)
    for key in labels:
        family_labels[groups[key]].update(labels[key])
    blocked_conflicts.update(family for family, values in family_labels.items() if len(values) > 1)
    rows = [(next(iter(labels[key])), examples[key]) for key in sorted(labels)
            if key not in contaminated and groups[key] not in blocked_conflicts]
    if not rows:
        raise ValueError("No independent messages remained after source screening.")
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["label", "text"])
        writer.writerows(rows)
    return {
        "raw": raw_count, "nonempty_normalized": labeled_count, "raw_year_counts_for_nonempty": dict(sorted(years.items())),
        "unique_templates": len(labels), "mixed_label_keys": len(ambiguous),
        "unique_keys_in_source_overlap_families": len(contaminated),
        "unique_keys_in_mixed_families_after_source_exclusion": sum(
            groups[key] in blocked_conflicts for key in set(labels) - contaminated),
        "remaining_source_labeled_messages": dict(sorted(Counter(label for label, _ in rows).items())),
        "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sources", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if ROOT in args.output.resolve().parents:
        parser.error("Choose a working directory outside the checkout for the message CSV.")
    print(json.dumps(prepare(args.sources, args.output), indent=2))
