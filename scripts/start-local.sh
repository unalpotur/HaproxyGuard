#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
profiles=()
checks=()
for option in "$@"; do
    case "$option" in
        --dev) profiles+=(--profile dev); checks+=(--dev) ;;
        --prod) profiles+=(--profile prod); checks+=(--prod) ;;
        *) echo "Usage: bash scripts/start-local.sh [--dev] [--prod]" >&2; exit 2 ;;
    esac
done
python3 scripts/check-ports.py "${checks[@]}"
if [[ " ${checks[*]} " == *" --prod "* && " ${checks[*]} " != *" --dev "* ]]; then
    export HAPROXY_STATS_ADDR="${HAPROXY_STATS_ADDR:-haproxy-prod:9999}"
fi
docker compose -f docker-compose.yml -f docker-compose.local.yml "${profiles[@]}" up --build -d
