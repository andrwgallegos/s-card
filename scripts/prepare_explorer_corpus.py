"""Build a deterministic training-only public SMS retrieval export, offline.

Run: python3 scripts/prepare_explorer_corpus.py
Optional exact token counts: --tokenizer-json /local/model/tokenizer.json

The default budget counts UTF-8 bytes plus two reserved special-token units.
It deliberately over-splits English SMS and does NOT report measured MiniLM
token counts. An embedding job must still enforce its own encoder input limit.
No embeddings, database writes or model downloads are performed here.
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.explorer_text import prepare_display_text  # noqa: E402

PREPARATION_VERSION = "explorer-prep-v1"
ALLOWED_LABELS = {"ham", "spam"}
ALLOWED_SPLITS = {"train", "validation", "test"}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


class TextBudget:
    def __init__(self, tokenizer_json=None):
        self.tokenizer = None
        self.metadata = {"mode": "utf8_bytes_with_special_reserve", "special_token_reserve": 2,
                         "exact_token_counts": False,
                         "note": "Conservative preparation units; encoder token counts must be verified during embedding."}
        if tokenizer_json is not None:
            try:
                from tokenizers import Tokenizer
            except ImportError as exc:
                raise ValueError("Exact local tokenization requires the tokenizers package.") from exc
            path = Path(tokenizer_json)
            self.tokenizer = Tokenizer.from_file(str(path))
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
            self.metadata = {"mode": "local_tokenizer_json", "exact_token_counts": True,
                             "tokenizer_sha256": sha256(path.read_bytes()),
                             "special_token_reserve": len(self.tokenizer.encode("").ids)}

    def count(self, text):
        if self.tokenizer is not None:
            return len(self.tokenizer.encode(text, add_special_tokens=True).ids)
        return len(text.encode("utf-8")) + 2

    def overlap_count(self, text):
        if self.tokenizer is not None:
            return len(self.tokenizer.encode(text, add_special_tokens=False).ids)
        return len(text.encode("utf-8"))


def split_text(text, budget, max_tokens=200, overlap=25):
    """Prefer sentence and word boundaries, with a hard verified budget bound."""
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text):
        while start < len(text) and text[start].isspace():
            start += 1
        if start == len(text):
            break
        lo, hi = start + 1, len(text)
        best = start
        while lo <= hi:
            mid = (lo + hi) // 2
            if budget.count(text[start:mid]) <= max_tokens:
                best, lo = mid, mid + 1
            else:
                hi = mid - 1
        if best == start:
            raise ValueError("Token budget cannot fit a single character.")
        end = best
        if end < len(text):
            candidate = text[start:end]
            boundaries = [m.end() for m in re.finditer(r"[.!?]\s+", candidate)]
            boundaries = [b for b in boundaries if b >= len(candidate) * 0.55]
            if not boundaries:
                boundaries = [m.end() for m in re.finditer(r"\s+", candidate)]
                boundaries = [b for b in boundaries if b >= len(candidate) * 0.55]
            if boundaries:
                end = start + boundaries[-1]
        while end > start and text[end - 1].isspace():
            end -= 1
        # A local WordPiece count need not be strictly monotone across word
        # boundaries. Check the final span rather than trusting binary search.
        while end > start and budget.count(text[start:end]) > max_tokens:
            end -= 1
        if end <= start:
            raise ValueError("Unable to produce a nonempty chunk inside the token budget.")
        chunk = text[start:end]
        chunks.append({"content": chunk, "display_start": start, "display_end": end,
                       "budget_units": budget.count(chunk),
                       "token_count": budget.count(chunk) if budget.tokenizer is not None else None})
        if end == len(text):
            break
        next_start = end
        if overlap:
            while next_start > start + 1 and budget.overlap_count(text[next_start - 1:end]) <= overlap:
                next_start -= 1
            # Prefer a whole-word overlap when a word boundary is available.
            while next_start < end and next_start > 0 and not text[next_start - 1].isspace():
                next_start += 1
        start = max(start + 1, next_start)
    return chunks


def read_verified_source(csv_path, manifest_path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw = csv_path.read_bytes()
    if sha256(raw) != manifest["processed_sha256"]:
        raise ValueError("Prepared public-message CSV digest does not match the frozen manifest.")
    with csv_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"message_id", "source_row", "label", "text", "split"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Public-message CSV is missing required columns.")
        rows = list(reader)
    if len(rows) != manifest["clean_rows"]:
        raise ValueError("Public-message CSV row count does not match the frozen manifest.")
    ids, source_rows = set(), set()
    for row in rows:
        if row["label"] not in ALLOWED_LABELS or row["split"] not in ALLOWED_SPLITS:
            raise ValueError("Public-message CSV contains an invalid label or split.")
        if not re.fullmatch(r"[0-9a-f]{64}", row["message_id"]):
            raise ValueError("Public-message CSV contains an invalid message ID.")
        if row["message_id"] in ids:
            raise ValueError("Public-message CSV contains duplicate message IDs.")
        ids.add(row["message_id"])
        try:
            source_row = int(row["source_row"])
        except ValueError as exc:
            raise ValueError("Public-message CSV contains an invalid source row.") from exc
        if source_row < 1 or source_row in source_rows:
            raise ValueError("Public-message CSV contains a nonpositive or duplicate source row.")
        source_rows.add(source_row)
    if dict(Counter(row["split"] for row in rows)) != manifest["split_counts"]:
        raise ValueError("Public-message split totals do not match the frozen manifest.")
    if dict(Counter(row["label"] for row in rows)) != manifest["label_counts"]:
        raise ValueError("Public-message label totals do not match the frozen manifest.")
    return rows, manifest


def build(csv_path, manifest_path, output_dir, max_tokens=200, overlap=25, tokenizer_json=None):
    if not 32 <= max_tokens <= 200 or not 0 <= overlap < max_tokens - 2:
        raise ValueError("Use max_tokens between 32 and 200 and overlap below max_tokens minus two.")
    rows, source = read_verified_source(csv_path, manifest_path)
    budget = TextBudget(tokenizer_json)
    settings = {"preparation_version": PREPARATION_VERSION, "split_policy": "train_only",
                "input_sha256": source["processed_sha256"], "max_input_units": max_tokens,
                "overlap_target_units": overlap, "tokenization": budget.metadata,
                "masking": "heuristic_email_url_phone_v1"}
    corpus_version = "explorer-" + sha256(json_bytes(settings))[:16]
    records, exclusions = [], []
    replacements = Counter({"email": 0, "url": 0, "phone": 0})
    eligible = sorted((row for row in rows if row["split"] == "train"), key=lambda row: row["message_id"])
    masked_messages, chunked_messages = 0, 0
    for row in eligible:
        prepared, counts = prepare_display_text(row["text"])
        if not prepared:
            exclusions.append({"message_id": row["message_id"], "source_row": int(row["source_row"]),
                               "reason": "empty_after_preparation"})
            continue
        replacements.update(counts)
        masked_messages += int(any(counts.values()))
        chunks = split_text(prepared, budget, max_tokens, overlap)
        chunked_messages += int(len(chunks) > 1)
        for number, chunk in enumerate(chunks):
            records.append({"chunk_id": f"msg:{row['message_id']}#{number}",
                            "message_id": row["message_id"], "source_row": int(row["source_row"]),
                            "label": row["label"], "split": "train", "source_type": "public_message",
                            "source_url": source["source_url"], "dataset": source["dataset"],
                            "chunk_no": number, "title": f"Public {row['label']} message (train split)",
                            "content": chunk["content"], "index_text": chunk["content"],
                            "display_text": chunk["content"], "token_count": chunk["token_count"],
                            "budget_units": chunk["budget_units"], "display_start": chunk["display_start"],
                            "display_end": chunk["display_end"], "corpus_version": corpus_version,
                            "preparation_version": PREPARATION_VERSION,
                            "content_sha256": sha256(chunk["content"].encode("utf-8")),
                            "original_content_sha256": sha256(row["text"].encode("utf-8"))})
    payload = b"".join((json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
                       for record in records)
    output_dir.mkdir(parents=True, exist_ok=True)
    stats = {"source_records": len(rows), "eligible_messages": len(eligible),
             "excluded_messages": len(exclusions), "prepared_messages": len(eligible) - len(exclusions),
             "chunks": len(records), "messages_with_multiple_chunks": chunked_messages,
             "eligible_labels": dict(sorted(Counter(row["label"] for row in eligible).items())),
             "held_out_messages_excluded": len(rows) - len(eligible),
             "messages_with_contact_masking": masked_messages,
             "contact_replacements": dict(replacements),
             "max_observed_input_units": max((record["budget_units"] for record in records), default=0)}
    manifest = {"corpus_version": corpus_version, "settings": settings, "counts": stats,
                "dataset": source["dataset"], "source_url": source["source_url"],
                "source_dataset_sha256": source["dataset_sha256"],
                "source_manifest_sha256": sha256(manifest_path.read_bytes()),
                "source_csv_sha256": source["processed_sha256"],
                "prepared_chunks_sha256": sha256(payload),
                "embedding_status": "not_generated_by_this_preparation_step",
                "limitations": ["Contact masking is heuristic and does not guarantee de-identification.",
                                "Public historical SMS is not representative of current scam prevalence.",
                                "No model training, embeddings, retrieval or LLM evaluation occurs in this step.",
                                "The embedding job must enforce the actual selected encoder input limit."],
                "attribution": "Almeida, Gomez Hidalgo and Yamakami (2011). UCI SMS Spam Collection. DOI 10.24432/C5CC84. Original source readme is retained in data/raw/readme."}
    (output_dir / "prepared_chunks.jsonl").write_bytes(payload)
    (output_dir / "corpus_manifest.json").write_bytes(json_bytes(manifest))
    (output_dir / "excluded_records.json").write_bytes(json_bytes(exclusions))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=ROOT / "data/processed/public_messages.csv")
    parser.add_argument("--source-manifest", type=Path, default=ROOT / "data/processed/manifest.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/processed/explorer")
    parser.add_argument("--max-tokens", type=int, default=200)
    parser.add_argument("--overlap", type=int, default=25)
    parser.add_argument("--tokenizer-json", type=Path, help="Local encoder tokenizer.json; no downloads occur.")
    args = parser.parse_args()
    try:
        result = build(args.input, args.source_manifest, args.output_dir, args.max_tokens,
                       args.overlap, args.tokenizer_json)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(2, f"Corpus preparation failed: {exc}\n")
    print(json.dumps({"corpus_version": result["corpus_version"], "counts": result["counts"],
                      "prepared_chunks_sha256": result["prepared_chunks_sha256"]}, indent=2))


if __name__ == "__main__":
    main()
