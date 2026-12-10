#!/usr/bin/env bash
# Collecte automatique de la grille de recette sur le S24 (Termux/Debian), une révision par worktree.
# Le backend de production (port 18000) n'est ni arrêté ni modifié : chaque révision tourne sur son
# propre port local (18100+n), avec le même fichier d'environnement, puis est arrêtée.
#
# Usage : DIKEVIA_TOKEN=... scripts/recette_runner.sh SORTIE "label|révision|REGLAGE=val,REGLAGE=val" ...
# Exemple :
#   scripts/recette_runner.sh ~/recette \
#     "ref_0612|048be7f" "actuel|ebdba7d" \
#     "patch_off|HEAD" \
#     "patch_on|HEAD|JURIS_SOURCE_DEDUP_ENABLED=true,JURIS_REASONING_SECTION_ENABLED=true"
#
# Variables : DATASETS (défaut : pilote 15 + jeu inédit), ENV_FILE (défaut ~/.dikevia/backend.env),
#             PYTHON (défaut python3), PAUSE (défaut 8 s entre questions), EMBED (none|fastembed).
set -euo pipefail
[ "$#" -ge 2 ] || { sed -n 2,16p "$0"; exit 2; }
: "${DIKEVIA_TOKEN:?Definissez DIKEVIA_TOKEN dans environnement, jamais en argument}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$1"; shift
ENV_FILE="${ENV_FILE:-$HOME/.dikevia/backend.env}"
PYTHON="${PYTHON:-python3}"
PAUSE="${PAUSE:-8}"
EMBED="${EMBED:-none}"
DATASETS="${DATASETS:-$REPO/docs/quality/fpt_pilot_15_v1.json $REPO/docs/quality/juris_unseen_eval_v1.json}"
[ -r "$ENV_FILE" ] || { echo "Fichier d'environnement illisible : $ENV_FILE" >&2; exit 2; }
mkdir -p "$OUT"; chmod 700 "$OUT"
dataset_args=(); for d in $DATASETS; do dataset_args+=(--dataset "$d"); done

index=0; server_pid=""
cleanup() { [ -n "$server_pid" ] && kill "$server_pid" 2>/dev/null || true; }
trap cleanup EXIT

for spec in "$@"; do
  IFS='|' read -r label rev flags <<<"$spec"
  [ -n "$label" ] && [ -n "$rev" ] || { echo "Spécification invalide : $spec" >&2; exit 2; }
  port=$((18100 + index)); index=$((index + 1))
  worktree="$OUT/worktrees/$label"
  git -C "$REPO" worktree remove --force "$worktree" 2>/dev/null || true
  git -C "$REPO" worktree add --detach "$worktree" "$rev" >/dev/null
  sha="$(git -C "$worktree" rev-parse --short HEAD)"
  echo "== $label : $rev ($sha) sur le port $port ${flags:+avec $flags}"
  (
    cd "$worktree/backend"
    set -a; . "$ENV_FILE"; set +a
    export DEBUG=false PYTHONPATH=.
    for kv in ${flags//,/ }; do export "$kv"; done
    exec "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port "$port" --workers 1
  ) >"$OUT/$label.server.log" 2>&1 &
  server_pid=$!
  for _ in $(seq 1 120); do
    curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && break
    kill -0 "$server_pid" 2>/dev/null || { echo "Le serveur $label s'est arrêté : voir $OUT/$label.server.log" >&2; exit 1; }
    sleep 1
  done
  curl -fsS "http://127.0.0.1:$port/health" >/dev/null || { echo "Serveur $label non prêt après 120 s." >&2; exit 1; }
  "$PYTHON" "$REPO/scripts/collect_juris_responses.py" collect "${dataset_args[@]}" \
    --label "$label" --out "$OUT/$label.json" --base-url "http://127.0.0.1:$port" \
    --pause "$PAUSE" --embed "$EMBED" --resume || echo "Collecte $label incomplète : relancer la même commande (reprise automatique)."
  kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true; server_pid=""
done
echo "Terminé. Ensuite : collect_juris_responses.py pair --run label=$OUT/label.json ... (voir docs/quality/PATCH_2026-12-09.md)"
