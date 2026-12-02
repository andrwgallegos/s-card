"""Recheck three public-source disagreements without emitting message bodies."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from gateway_holdout import ROOT, sample_messages


def browser_results(text):
    outputs = {}
    for filename in ("score_gateway_browser.mjs", "compare_character_external.mjs"):
        proc = subprocess.run(
            ["node", str(ROOT / "evaluation" / filename)], input=json.dumps([text]),
            check=True, capture_output=True, text=True,
        )
        outputs[filename] = json.loads(proc.stdout)
    word = outputs["score_gateway_browser.mjs"]["protect"]
    pair = outputs["compare_character_external.mjs"]["profiles"]["protect"]
    readers = {"word": word, "character": pair["incumbent"], "transfer": pair["candidate"]}
    return {reader: next(label for label in ("ham", "spam", "review") if counts[label] == 1)
            for reader, counts in readers.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gateway", type=Path, help="Pinned public gateway CSV")
    parser.add_argument("telephony", type=Path, help="Pinned Login.gov English telephony YAML")
    args = parser.parse_args()
    _, gateway = sample_messages(args.gateway)
    source = args.telephony.read_bytes()
    if hashlib.sha256(source).hexdigest() != "7a45aa1dd236430f3d0fdd5bfad8c4d1c7561273cdcb1f3584a6331bfb8dc02a":
        parser.error("Expected the pinned Login.gov English locale file")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e",
         "import fs from 'node:fs'; import yaml from 'js-yaml';"
         "process.stdout.write(yaml.load(fs.readFileSync(0, 'utf8')).en.telephony.account_recovery_notice.sms);"],
        input=source, cwd=ROOT, capture_output=True, check=True,
    )
    cases = {f"gateway_{rank}": browser_results(gateway[rank - 1][1]) for rank in (812, 472)}
    cases["gsa_account_recovery_notice"] = browser_results(proc.stdout.decode("utf-8"))
    print(json.dumps(cases, indent=2))


if __name__ == "__main__":
    main()
