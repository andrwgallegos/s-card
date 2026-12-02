#!/usr/bin/env bash
# Run from the project's Python ML environment with Node 22+ and curl.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
case "${1:-}" in
  ''|--with-delivery) ;;
  *) echo 'Usage: bash evaluation/reproduce_feedback.sh [--with-delivery]' >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then echo 'Pass at most one option.' >&2; exit 2; fi
study_dir=$(mktemp -d "${TMPDIR:-/tmp}/scard-feedback.XXXXXXXX")
trap 'rm -rf -- "$study_dir"' EXIT
curl -fsSL --retry 2 'https://raw.githubusercontent.com/AbayomiAlli/SMS-Spam-Dataset/228408132fe5ab4edd884e8111c693bc1eabe385/ExAIS_SMS%20Spam%20Dataset.zip' -o "$study_dir/exais.zip"
curl -fsSL --retry 2 'https://raw.githubusercontent.com/reportsmishing/Smishing-Dataset-IMC25/a6175560b57387199871e51fbef6bc523d2516b4/dataset/final_dataset_output.csv' -o "$study_dir/imc25.csv"
include_delivery=${1:-}
set -- --sources "$study_dir" --output-dir "$study_dir"
if [ "$include_delivery" = '--with-delivery' ]; then
  curl -fsSL --retry 2 'https://www.usps.com/sms-tracking/' -o "$study_dir/usps.html"
  set -- "$@" --usps "$study_dir/usps.html"
fi
python3 evaluation/feedback_data.py "$@"
node tests/feedback_replay.mjs
node evaluation/feedback_replay.mjs "$study_dir/events.jsonl" > "$study_dir/replay.json"
cmp evidence/feedback/replay.json "$study_dir/replay.json"
echo 'Chronological counts and paired intervals match the published results.'
if [ "$include_delivery" = '--with-delivery' ]; then
  node evaluation/feedback_delivery.mjs "$study_dir/delivery-controls.jsonl" > "$study_dir/delivery.json"
  cmp evidence/feedback/delivery.json "$study_dir/delivery.json"
  echo 'Both feedback configurations reproduced all five postal control outcomes.'
fi
