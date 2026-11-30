"""Compare both frozen browser readers on the pinned gateway sample; emit aggregate counts."""

import argparse
import json
from pathlib import Path
import subprocess

from gateway_holdout import ROOT, sample_messages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Pinned researchers' phishing_messages.csv")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--agreement-output", type=Path,
                        help="also measure agreement and review on the identical sample")
    parser.add_argument("--candidate-output", type=Path,
                        help="also compare the offline transfer candidate with the frozen character reader")
    args = parser.parse_args()
    result, examples = sample_messages(args.source)
    published = json.loads((ROOT / "evidence/showcase/gateway_holdout.json").read_text(encoding="utf-8"))
    if len(examples) != published["sample_n"] or result["sample_ids_sha256"] != published["sample_ids_sha256"]:
        raise ValueError("Selected messages differ from the published benchmark")
    texts = json.dumps([text for _, text in examples])
    for key, script in (("word", "score_gateway_browser.mjs"), ("character", "score_character_gateway.mjs")):
        proc = subprocess.run(["node", str(ROOT / "evaluation" / script)], input=texts, text=True,
                              capture_output=True, check=True)
        result[key] = json.loads(proc.stdout)
    if result["word"] != published["browser"]:
        raise ValueError("Word model results differ from the pinned baseline")
    result["scope"] = ("Known phishing messages from public gateways. This sample has no legitimate messages; "
                       "counts cannot establish precision, false-alarm rate or ordinary inbox prevalence.")
    print(json.dumps({"sample_n": result["sample_n"], "word": result["word"], "character": result["character"]}))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if args.candidate_output:
        proc = subprocess.run(["node", str(ROOT / "evaluation/compare_character_external.mjs")],
                              input=texts, text=True, capture_output=True, check=True)
        transfer = json.loads(proc.stdout)
        previous = json.loads((ROOT / "frontend/public/character-gateway-v1.json").read_text())
        for profile, counts in transfer["profiles"].items():
            if counts["incumbent"] != previous["character"]["profiles"][profile]:
                raise ValueError("Incumbent character results differ from the published benchmark")
            if sum(sum(row.values()) for row in counts["incumbent_to_candidate"].values()) != len(examples):
                raise ValueError("Paired counts do not cover the entire gateway sample")
        metadata = {key: result[key] for key in (
            "source_url", "source_sha256", "observed_years_utc", "sample_n", "sample_ids_sha256", "selection")}
        metadata["scope"] = ("Positive-only public gateway phishing from 2022–2023. "
                             "Published benchmark predates this experiment. Different source, overlapping era. "
                             "No estimate of legitimate false alarms, predictive precision or current inbox performance.")
        args.candidate_output.write_text(json.dumps({**metadata, **transfer}, indent=2) + "\n", encoding="utf-8")
    if args.agreement_output:
        proc = subprocess.run(["node", str(ROOT / "evaluation/agreement.mjs"), "--gateway"],
                              input=texts, text=True, capture_output=True, check=True)
        profiles = json.loads(proc.stdout)
        for profile, counts in profiles.items():
            if sum(counts.values()) != result["sample_n"]:
                raise ValueError("Incomplete agreement results for " + profile)
        comparison = {"rule": "agreement-v1", "sample_n": result["sample_n"],
                      "source_sha256": result["source_sha256"], "sample_ids_sha256": result["sample_ids_sha256"],
                      "observed_years_utc": result["observed_years_utc"], "scope": result["scope"],
                      "profiles": profiles}
        args.agreement_output.write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(comparison))


if __name__ == "__main__":
    main()
