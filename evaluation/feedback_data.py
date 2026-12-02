"""Prepare locally held SMS for the feedback study. See docs/feedback/sources.md."""
import argparse
import csv
from collections import Counter
from datetime import datetime
import html
import io
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
from transfer_data import SOURCES, checked, digest, families, original_rows, template

EXAIS_SHA = "5911f5bb8ec6a6bf29068de1a44f27cad660d2334a446f2e3cf11220d8bdf222"
USPS_CONTROLS = {
    "b4718f7c8a378381ffa5663024c75dceb7ac5bd761eb370892dcc17673ff9c10": "usps-pickup",
    "e042c231e31df08455afdbee45a58eddbdcae4f0768ffdbf29d9938377a6ad17": "usps-expected",
    "dc353061e126e8587d55346afb9b2729c44223cb4f3769a1734cf90ead8385b6": "usps-update",
    "2c04331bdae86ee557720f013b07722ccb6ba22db067f3376b6f3c4bf4e48ffe": "usps-exception",
}
POSTAL = re.compile(r"\b(?:usps|united states postal service|u\.?s\.? postal service)\b", re.I)


def exais_rows(path, counts):
    """Order each export by its local clock; two source files use US date order."""
    with ZipFile(checked(path, EXAIS_SHA)) as archive:
        for name in sorted(archive.namelist()):
            match = re.fullmatch(r"ExAIS_SMS Spam Dataset/USER (\d+)\.csv", name)
            if not match:
                continue
            index = int(match[1])
            fmt = "%m/%d/%Y %H:%M" if index in (2, 15) else "%d/%m/%Y %H:%M"
            with io.TextIOWrapper(archive.open(name), encoding="utf-8-sig", newline="") as stream:
                for row in csv.reader(stream):
                    counts["archive_rows"] += 1
                    if row[0].strip().upper() != "SMS" or row[1].strip().lower() != "receive":
                        counts["excluded_nonincoming"] += 1
                        continue
                    label = row[6].strip().lower()
                    if label not in {"ham", "spam"}:
                        raise ValueError("Unexpected ExAIS label")
                    try:
                        time = datetime.strptime(row[4].strip(), fmt).isoformat(timespec="minutes")
                    except ValueError:
                        counts["excluded_missing_or_invalid_local_time"] += 1
                        continue
                    # Column 24 in export 2 is a second annotation, sometimes conflicting
                    # with column 6. Never pass it to the classifier or use it as feedback.
                    body_cells = row[7:24] if index == 2 else row[7:]
                    while body_cells and not body_cells[-1].strip():
                        body_cells.pop()
                    body = ",".join(body_cells)
                    yield dict(cohort="exais", user=f"export-{index:02d}", time=time, text=body, label=label)


def report_day(value):
    """Keep only ISO dates or full years paired with a written English month."""
    value = value.strip()
    iso = re.search(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)", value)
    if iso:
        try:
            return datetime.strptime(iso[1], "%Y-%m-%d").date().isoformat()
        except ValueError:
            return None
    month = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
             r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
    day = r"(\d{1,2})(?:st|nd|rd|th)?"
    forward = re.search(r"\b" + day + r"\s+(" + month + r"),?\s+(20\d{2})\b", value, re.I)
    reverse = re.search(r"\b(" + month + r")\s+" + day + r",?\s+(20\d{2})\b", value, re.I)
    if forward:
        dd, mm, yyyy = forward.groups()
    elif reverse:
        mm, dd, yyyy = reverse.groups()
    else:
        return None
    try:
        return datetime.strptime(f"{dd} {mm[:3]} {yyyy}", "%d %b %Y").date().isoformat()
    except ValueError:
        return None


def imc_rows(path, counts):
    with checked(path, SOURCES["imc"][1]).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            counts["archive_rows"] += 1
            if row["language"] != "English" or row["scam_type"] not in ("delivery", "banking"):
                counts["excluded_language_or_type"] += 1
                continue
            time = report_day(row["time"])
            if not time:
                counts["excluded_no_unambiguous_calendar_date"] += 1
                continue
            yield dict(cohort="imc", user="pooled-simulation", time=time, text=row["text"],
                       label="spam", subtype=row["scam_type"])


def screen(rows, blocked, counts):
    eligible = []
    for row in rows:
        body = row["text"]
        key = template(body)
        if not key or len(body.encode("utf-16-le")) > 10000:
            counts["excluded_empty_or_over_ui_limit"] += 1
            continue
        eligible.append((row, key))
    groups = families({key for _, key in eligible} | blocked)
    blocked_groups = {groups[key] for key in blocked}
    result = []
    for row, key in eligible:
        if groups[key] in blocked_groups:
            counts["excluded_uci_wording_family"] += 1
            continue
        row["exact"] = digest(row["text"])
        row["family"] = digest(groups[key])
        result.append(row)
    return sorted(result, key=lambda row: (row["time"], row["user"], row["exact"]))


def delivery_controls(usps_page, reports):
    # Pin message strings instead of volatile website headers, navigation or analytics.
    page = usps_page.read_text(encoding="utf-8")
    controls = {}
    for snippet in re.findall(r"<(?:li|p)>(USPS.*?)</(?:li|p)>", page, re.I | re.S):
        text = " ".join(html.unescape(re.sub(r"<[^>]*>", "", snippet)).split())
        kind = USPS_CONTROLS.get(digest(text))
        if kind:
            controls[kind] = dict(kind=kind, label="ham", time=None, text=text)
    if set(controls) != set(USPS_CONTROLS.values()):
        raise ValueError("USPS examples changed or could not be parsed")
    cutoff = reports[len(reports) * 7 // 10]["time"]
    postal = [row for row in reports if row["subtype"] == "delivery" and POSTAL.search(row["text"])]
    earlier = next(row for row in postal if row["time"] < cutoff)
    later = next(row for row in postal if row["time"] >= cutoff and row["exact"] != earlier["exact"])
    for kind, row in (("imc-usps-earlier", earlier), ("imc-usps-later", later)):
        controls[kind] = dict(kind=kind, time=row["time"], text=row["text"], label=row["label"])
    return list(controls.values())


def save_private(rows, target):
    """Write raw research data with owner-only permissions, outside the repository."""
    if ROOT == target.resolve() or ROOT in target.resolve().parents:
        raise ValueError("Write local research inputs outside the public checkout")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as output:
        try:
            for row in rows:
                output.write(json.dumps(row, ensure_ascii=False) + "\n")
        except BaseException:
            os.unlink(output.name)
            raise
    os.replace(output.name, target)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sources", type=Path, required=True, help="Directory containing exais.zip and imc25.csv")
    p.add_argument("--usps", type=Path, help="Optional USPS Text Tracking FAQ HTML for the delivery controls")
    p.add_argument("--output-dir", type=Path, required=True, help="Private scratch folder outside Git")
    args = p.parse_args()
    # Both deployed word and character readers were fitted only to UCI. Exclude
    # all UCI splits to avoid even release-validation/test wording matches.
    blocked = {template(row["text"]) for row in original_rows()} - {""}
    stats = {"exais": Counter(), "imc": Counter()}
    exais = screen(exais_rows(args.sources / "exais.zip", stats["exais"]), blocked, stats["exais"])
    reports = screen(imc_rows(args.sources / "imc25.csv", stats["imc"]), blocked, stats["imc"])
    for rows in [exais, reports]:
        metadata = stats[rows[0]["cohort"]]
        metadata.update({"included_" + k: v for k, v in Counter(row["label"] for row in rows).items()})
        metadata["profiles"] = len({row["user"] for row in rows})
        metadata["first_time"] = rows[0]["time"]
        metadata["last_time"] = rows[-1]["time"]
    save_private(exais + reports, args.output_dir / "events.jsonl")
    if args.usps:
        controls = delivery_controls(args.usps, reports)
        save_private(controls, args.output_dir / "delivery-controls.jsonl")
    print(json.dumps(stats, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
