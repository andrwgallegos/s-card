#!/usr/bin/env bash
# Launch the isolated presentation on the same Docker network used by the tunnel.
set -euo pipefail
cd "$(dirname "$0")/.."
action="${1:-start}"
case "$action" in
  start|--share|--set-password|--password|--stop) ;;
  *) echo 'Usage: bash scripts/showcase.sh [--share | --set-password | --password | --stop]' >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then echo 'Choose one action at a time.' >&2; exit 2; fi
project=scard-showcase5
compose=(docker compose -p "$project" -f docker-compose.yml)
if [ "$action" = '--stop' ]; then
  "${compose[@]}" stop frontend backend
  exit 0
fi

umask 077
settings="${XDG_CONFIG_HOME:-$HOME/.config}/scard-showcase"
chosen="$settings/team-password"
generated="$settings/presenter-password"

validate_password() {
  python3 -c 'import os,sys; p=os.environ["SCARD_PRESENTER_PASSWORD"]; sys.exit(0 if p.strip() and 7 <= len(p) <= 256 else "Choose a team password between 7 and 256 characters.")'
}

# User-selected passwords take priority. Existing unattended deployments still
# use their exported variable or the original randomly generated host file.
compose_options=(-d --build)
if [ "$action" = '--set-password' ]; then
  printf 'New team password (typing is hidden): ' >&2
  IFS= read -r -s SCARD_PRESENTER_PASSWORD || { echo 'Password entry cancelled.' >&2; exit 1; }
  printf '\nRepeat the team password: ' >&2
  IFS= read -r -s confirmation || { echo 'Password entry cancelled.' >&2; exit 1; }
  printf '\n' >&2
  if [ "$confirmation" != "$SCARD_PRESENTER_PASSWORD" ]; then echo 'The entries differ. Run --set-password again.' >&2; exit 1; fi
  unset confirmation
  export SCARD_PRESENTER_PASSWORD
  validate_password
  mkdir -p "$settings"
  temp_secret=$(mktemp "$settings/presenter.XXXXXXXX")
  trap 'rm -f "$temp_secret"' EXIT
  printf '%s\n' "$SCARD_PRESENTER_PASSWORD" > "$temp_secret"
  mv -f "$temp_secret" "$chosen"
  trap - EXIT
  # A successful rename commits the new desired state even if Docker is down.
  rm -f "$generated"
  echo 'Team password saved on this computer. If startup is interrupted, rerun bash scripts/showcase.sh.'
  compose_options+=(--force-recreate)
elif [ -f "$chosen" ]; then
  SCARD_PRESENTER_PASSWORD=$(cat "$chosen")
elif [ -z "${SCARD_PRESENTER_PASSWORD:-}" ]; then
  if [ ! -f "$generated" ]; then
    if [ "$action" = '--password' ]; then echo 'Start the showcase once to create the team password.' >&2; exit 1; fi
    mkdir -p "$settings"
    temp_secret=$(mktemp "$settings/presenter.XXXXXXXX")
    trap 'rm -f "$temp_secret"' EXIT
    python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > "$temp_secret"
    if ! ln "$temp_secret" "$generated" 2>/dev/null && [ ! -f "$generated" ]; then
      echo 'Could not save the presenter password on this computer.' >&2; exit 1
    fi
    rm -f "$temp_secret"
    trap - EXIT
  fi
  SCARD_PRESENTER_PASSWORD=$(cat "$generated")
fi
export SCARD_PRESENTER_PASSWORD
validate_password
if [ "$action" = '--password' ]; then printf '%s\n' "$SCARD_PRESENTER_PASSWORD"; exit 0; fi

export FRONTEND_BIND=127.0.0.1
export FRONTEND_PORT="${FRONTEND_PORT:-8695}"
"${compose[@]}" up "${compose_options[@]}" --wait --wait-timeout 180 backend frontend
url="http://127.0.0.1:$FRONTEND_PORT"
python3 scripts/check_running_app.py --url "$url"
python3 scripts/check_presenter_login.py
echo "Visitor demo: $url/#presentation"
echo "Presenter room: $url/#presentation/team"
echo 'To see the team password on this computer, run: bash scripts/showcase.sh --password'
if [ "$action" = '--share' ]; then
  echo 'Use the HTTPS address printed by Cloudflare. Press Control-C here to end this tunnel.'
  exec docker run --rm -i --network "${project}_app_net" cloudflare/cloudflared:latest tunnel --no-autoupdate --protocol http2 --url http://frontend:8680
fi
