"""Create public research splits without exporting messages or sender metadata."""

import csv
import hashlib
import re
from collections import Counter, defaultdict
from math import ceil
from train_character import REGISTRY, REGISTRY_SHA
from nus_source import iter_nus_sent

SOURCES = {
    "mishra": (
        "Mishra-Soni_5971.csv",
        "649844f1c62a6b27e145eaf17a65f7010c56c390e11a794ea8329993a05ba71e",
    ),
    "imc": ("imc25.csv", "1bbd1e9e82c3ea023112207b80da268a5c4a07d2353c2b0898360ab037fa9a64"),
}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def study_text(text):
    """Keep in parity with frontend/study-character.mjs."""
    text = re.sub(r"<[A-Za-z_][^<>\r\n]{0,80}>", " ", text)
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", " email ", text, flags=re.I | re.A)
    text = re.sub(
        r"(?:https?://|www\.)[^\s<>]+|\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,24}(?:[/?#][^\s<>]*)?",
        " link ",
        text,
        flags=re.I | re.A,
    )
    return re.sub(r"\+?[0-9][0-9() .-]{5,}[0-9]", " number ", text)


def template(text):
    lowered = study_text(text).lower()
    return " ".join(re.findall("[a-z]+|0", re.sub(r"[0-9]+", "0", lowered)))


def checked(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Expected different bytes for {path.name}")
    return path


def original_rows():
    with checked(REGISTRY, REGISTRY_SHA).open(newline="", encoding="utf-8") as stream:
        return [
            dict(text=r["text"], label=r["label"], source="uci", split=r["split"])
            for r in csv.DictReader(stream)
        ]


def eligible(directory):
    for source, (filename, checksum) in SOURCES.items():
        with checked(directory / filename, checksum).open(encoding="utf-8-sig", newline="") as stream:
            for r in csv.DictReader(stream):
                if source == "imc":
                    if r["language"] != "English" or not r["scam_type"].strip():
                        continue
                    label, text = "spam", r["text"]
                else:
                    labels = {"ham": "ham", "spam": "spam", "smishing": "spam"}
                    label, text = labels[r["LABEL"].strip().lower()], r["TEXT"]
                if text.strip() and len(text.encode("utf-16-le")) <= 10000:
                    yield {"source": source, "label": label, "text": text}
    for text in iter_nus_sent(directory):
        if text.strip() and len(text.encode("utf-16-le")) <= 10000:
            yield {"source": "nus_proxy", "label": "ham", "text": text}


def families(keys):
    """Exact Jaccard >= 0.75 on word trigram sets, across all sources.

    Prefix indexing in global (frequency, lexical) order limits comparisons.
    A pair can only meet the threshold if its smaller set has at least 75%
    as many elements as its larger set. Connected pairs form a single unit.
    """
    keys = sorted(keys)
    parent = list(range(len(keys)))

    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    sets = []
    frequency = Counter()
    for key in keys:
        w = key.split()
        grams = {tuple(w[j : j + 3]) for j in range(len(w) - 2)} or {tuple(w)}
        sets.append(grams)
        frequency.update(grams)
    index = defaultdict(list)
    for i, grams in enumerate(sets):
        prefix_len = len(grams) - ceil(0.75 * len(grams)) + 1
        prefix = sorted(grams, key=lambda s: (frequency[s], s))[:prefix_len]
        candidates = {j for s in prefix for j in index[s]}
        for j in candidates:
            other = sets[j]
            if 4 * min(len(grams), len(other)) < 3 * max(len(grams), len(other)):
                continue
            common = len(grams & other)
            if 4 * common >= 3 * (len(grams) + len(other) - common):
                left, right = root(i), root(j)
                if left != right:
                    parent[max(left, right)] = min(left, right)
        for s in prefix:
            index[s].append(i)
    return {key: keys[root(i)] for i, key in enumerate(keys)}


def prepare(directory, gateway_texts):
    uci = original_rows()
    blocked = {template(r["text"]) for r in uci}
    blocked.update(template(t) for t in gateway_texts)
    rows = list(eligible(directory))
    by_key = defaultdict(list)
    for row in rows:
        key = template(row["text"])
        if key:
            by_key[key].append(row)
    connected = families(set(by_key) | blocked)
    excluded = {connected[k] for k in blocked}
    by_family = defaultdict(list)
    audit = {s: Counter() for s in (*SOURCES, "nus_proxy")}
    proxy = []
    for key, items in by_key.items():
        family = connected[key]
        if family in excluded:
            for row in items:
                audit[row["source"]]["matched_uci_or_gateway_family"] += 1
        else:
            by_family[family].extend(items)
    extra = []
    for family, items in sorted(by_family.items()):
        labeled = [r for r in items if r["source"] != "nus_proxy"]
        if labeled:
            audit["nus_proxy"]["shared_with_labeled_family"] += len(items) - len(labeled)
            items = labeled
        if len({r["label"] for r in items}) != 1:
            for row in items:
                audit[row["source"]]["conflicting_family_rows"] += 1
            continue
        member = min(items, key=lambda r: (digest(r["text"]), r["source"]))
        for row in items:
            audit[row["source"]]["rows_in_usable_families"] += 1
        fingerprint = digest("scard-study-v2|" + family)
        if member["source"] == "nus_proxy":
            proxy.append(dict(member, family=fingerprint, split="train"))
            continue
        bucket = int(fingerprint[:8], 16) % 100
        split = "train" if bucket < 70 else "validation" if bucket < 85 else "test"
        extra.append(dict(member, family=fingerprint, split=split))
    extra.extend(sorted(proxy, key=lambda r: r["family"])[:3000])
    for row in rows:
        audit[row["source"]]["eligible_rows"] += 1
    for row in extra:
        audit[row["source"]][row["split"] + "_" + row["label"]] += 1
    return uci + extra, audit
