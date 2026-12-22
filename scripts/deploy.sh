#!/usr/bin/env bash
# Deploy the upstream main to the running service. Runs on the home server:
#
#   ssh homeserver code/side-projects/tidemark/scripts/deploy.sh
#
# The new version is fetched and built in a temporary worktree while the old service runs untouched: the service reads
# template/ and apps/ui/dist from its checkout on every request, so pulling there first would mix the two versions.
# Then: stop, switch the checkout and dist, run the pending `tidemark migrate` steps, start, check /api/items.
# Any failure or signal after the stop puts back the commit, dist and, when steps ran, _data and the page files.
# Steps write files that Syncthing carries to the Mac, so its folders holding them are paused until the outcome is sure.
#
# Backups: $TIDEMARK_STATE/backups/<timestamp>/ (items.json; with pending steps all of _data and every file they list;
# `commit`, the one that ran before; `steps-started`, when the backup was complete and the steps began; `outcome`, once
# the deploy or its way back is complete). One without an outcome is of a deploy that was killed or could not restore:
# the files may be half migrated, so the next run stops there unless TIDEMARK_PROCEED=1.
# A test setup sets every variable below; the unit must run the checkout on the port, or nothing happens.
set -euo pipefail

CHECKOUT=${TIDEMARK_CHECKOUT:-$HOME/code/side-projects/tidemark}
UNIT=${TIDEMARK_UNIT:-tidemark.service}
PORT=${TIDEMARK_PORT:-8095}
STATE=${TIDEMARK_STATE:-$HOME/.local/state/tidemark}
WAIT=${TIDEMARK_WAIT:-20}  # seconds the started service has to answer
SYNCTHING=${SYNCTHING_CONFIG:-$HOME/.local/state/syncthing/config.xml}
PROCEED=${TIDEMARK_PROCEED:-}  # 1: deploy from the files as they are, although an earlier backup is unfinished
export TIDEMARK_CONFIG=${TIDEMARK_CONFIG:-$HOME/.config/tidemark/config.toml}  # names the data folder and the roots

DIST=$CHECKOUT/apps/ui/dist
PAUSED=$STATE/syncthing-paused  # the folder ids to resume; left behind only by a deploy that was killed
work='' prev='' backup='' data='' plan='' conflicts='' unfinished=''
stopped=false migrating=false broken=false

say() { echo "deploy: $*"; }
die() { say "$*" >&2; exit 1; }
service() { systemctl --user "$1" "$UNIT"; }
sync_venv() { uv sync --quiet --no-dev --frozen --project "$1"; }
migrate() { uv run --quiet --no-dev --frozen --project "$1" tidemark migrate "${@:2}"; }

healthy() {  # the service answers in time
  local end=$((SECONDS + WAIT))
  while ((SECONDS < end)); do
    if service is-active >/dev/null &&
      [[ $(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1:$PORT/api/items") == 200 ]]; then return 0; fi
    sleep 0.5
  done
  return 1
}

# ---------- Syncthing ----------

syncthing() {  # <method> <path under /rest/> [body]
  local gui; gui=$(sed -n '/<gui/,/<\/gui>/p' "$SYNCTHING")
  curl -sSf -m 300 -X "$1" "http://$(sed -n 's:.*<address>\(.*\)</address>.*:\1:p' <<<"$gui")/rest/$2" ${3:+-d "$3"} \
    -K <(sed -n 's|.*<apikey>\(.*\)</apikey>.*|header = "X-API-Key: \1"|p' <<<"$gui")
}

list_conflicts() {
  jq -r '.roots[], .data_dir' <<<"$plan" | while read -r dir; do find "$dir/" -name '*.sync-conflict-*' 2>/dev/null || true; done | sort -u
}

pause_syncthing() {  # the folders that hold, or lie in, a served root, _data or a file to write
  local folders wants id path want
  folders=$(syncthing GET config/folders | jq -r '.[] | select(.paused | not) | "\(.id)\t\(.path)"')
  wants=$(jq -r '.roots[], .data_dir, .pending[].files[]' <<<"$plan" | xargs -d '\n' realpath -m)
  while IFS=$'\t' read -r id path; do
    path=$(realpath -m "${path/#\~/$HOME}")
    while read -r want; do
      if [[ $want/ == "$path"/* || $path/ == "$want"/* ]]; then
        echo "$id" >>"$PAUSED"  # before the call, so that a kill in between leaves the id behind
        syncthing PATCH "config/folders/$id" '{"paused": true}'
        say "Syncthing folder $id paused"
        break
      fi
    done <<<"$wants"
  done <<<"$folders"
}

still_paused() { sort -u "$PAUSED" | paste -sd ' ' -; }

resume_syncthing() {  # then wait for the folders to settle, and name the conflicts that brought
  local id ids end new
  ids=$(sort -u "$PAUSED")
  rm -f "$PAUSED"
  for id in $ids; do
    if ! syncthing PATCH "config/folders/$id" '{"paused": false}'; then
      echo "$id" >>"$PAUSED"
      say "Syncthing folder $id did not resume: do it by hand, or deploy again"
      continue
    fi
    say "Syncthing folder $id resumed"
    syncthing POST "db/scan?folder=$id" || say "Syncthing folder $id: the scan failed"
    end=$((SECONDS + 60))
    until syncthing GET "db/status?folder=$id" | jq -e '.state == "idle" and .needTotalItems == 0' >/dev/null; do
      if ((SECONDS > end)); then say "Syncthing folder $id is still syncing: look for new conflicts later"; break; fi
      sleep 1
    done
  done
  new=$(comm -13 <(echo "$conflicts") <(list_conflicts))
  if [[ -n $new ]]; then say "NEW SYNC CONFLICTS:"; echo "$new"; fi
}

# ---------- data ----------

back_up() {  # _data and every file the steps write; the ones they create are noted, to be removed again
  local files f
  if [[ -d $data ]]; then cp -a "$data" "$backup/_data"; else mkdir "$backup/_data"; fi
  mkdir "$backup/files"
  touch "$backup/written" "$backup/created"
  files=$(jq -r '.pending[].files[]' <<<"$plan" | xargs -r -d '\n' realpath -m)
  while read -r f; do
    if [[ -z $f ]]; then
      continue
    elif [[ -e $f ]]; then
      cp -a --parents "$f" "$backup/files"
      echo "$f" >>"$backup/written"
    else
      echo "$f" >>"$backup/created"
    fi
  done <<<"$files"
}

restore() {  # the failed state of _data stays in the backup folder
  local f ok=true
  if [[ -d $data ]]; then mv "$data" "$backup/_data.failed" || return 1; fi
  cp -a "$backup/_data" "$data" || ok=false
  while read -r f; do
    { mkdir -p "$(dirname "$f")" && cp -a --remove-destination "$backup/files$f" "$f"; } || ok=false
  done <"$backup/written"
  while read -r f; do rm -f "$f" || ok=false; done <"$backup/created"
  $ok
}

unfinished_backups() {
  local b
  for b in "$STATE"/backups/*; do
    if [[ -e $b/commit && ! -e $b/outcome ]]; then echo "$b"; fi
  done
}

swap_dist() {  # <the dist to take> <name for the one it replaces, which goes with the worktree>
  if [[ ! -d $1 ]]; then return; fi
  if [[ -d $DIST ]]; then mv "$DIST" "$work/dist.$2" || return 1; fi
  mv "$1" "$DIST"
}

# ---------- the way back ----------

roll_back() {
  say "rolling back to ${prev:0:7}"
  service stop
  if $migrating; then
    if ! restore; then
      broken=true
      say "RESTORE FAILED: the service stays stopped and Syncthing paused; the files are in $backup"
      return
    fi
    say "_data and the listed files restored from $backup"
  fi
  if git -C "$CHECKOUT" reset --quiet --keep "$prev" && sync_venv "$CHECKOUT" && swap_dist "$backup/dist" new; then
    echo "rolled back to $prev" >"$backup/outcome"
  else
    say "COULD NOT GO BACK to ${prev:0:7}: its app is in $backup/dist" >&2
  fi
  service start
  if healthy; then say "the previous version answers again"; else say "THE PREVIOUS VERSION DOES NOT ANSWER"; fi
}

finish() {
  local code=$?
  trap '' INT TERM HUP PIPE
  set +e
  if $stopped; then roll_back; fi
  if [[ -s $PAUSED ]] && ! $broken; then resume_syncthing; fi
  if [[ -n $work ]]; then
    git -C "$CHECKOUT" worktree remove --force "$work/src"
    rm -rf "$work"
  fi
  if ((code)); then say "FAILED, nothing deployed" >&2; fi
  if [[ -s $PAUSED ]]; then
    say "Syncthing folders STILL PAUSED: $(still_paused)" >&2
    if ((code == 0)); then code=1; fi
  fi
  exit "$code"
}

# ---------- deploy ----------

report_leftovers() {  # of a deploy that was killed; first, since any check may end this one
  local state b; state=$(service is-active || true)
  if [[ $state != active ]]; then say "$UNIT is $state" >&2; fi
  if [[ -s $PAUSED ]]; then say "Syncthing folders still paused from a deploy that was cut off: $(still_paused)" >&2; fi
  unfinished=$(unfinished_backups)
  if [[ -z $unfinished ]]; then return; fi
  while read -r b; do
    if [[ -e $b/steps-started ]]; then state="the migrate steps had started"; else state="no migrate step had started, the data is as it was"; fi
    say "unfinished backup: $b ($(cut -c1-7 "$b/commit") ran before; $state)" >&2
  done <<<"$unfinished"
  [[ $PROCEED == 1 ]] || die "nothing done: put the files of a started migration back or keep them as they are (README, Deploy), then run with TIDEMARK_PROCEED=1"
}

pending() { [[ $(jq '.pending | length' <<<"$plan") != 0 ]]; }

main() {
  local tool start target b
  for tool in systemctl jq flock curl uv pnpm; do
    command -v "$tool" >/dev/null || die "$tool is missing (this runs on the home server)"
  done
  start=$(systemctl --user show -p ExecStart --value "$UNIT")
  [[ $start == *" --project $CHECKOUT "* && $start == *" --port $PORT "* ]] || die "$UNIT does not run $CHECKOUT on port $PORT"
  mkdir -p "$STATE"
  exec 9>"$STATE/deploy.lock"
  flock -n 9 || die "another deploy is running"
  report_leftovers
  [[ -z $(git -C "$CHECKOUT" status --porcelain --untracked-files=no) ]] || die "$CHECKOUT has uncommitted changes"
  git -C "$CHECKOUT" fetch --quiet
  prev=$(git -C "$CHECKOUT" rev-parse HEAD)
  target=$(git -C "$CHECKOUT" rev-parse '@{upstream}')
  git -C "$CHECKOUT" merge-base --is-ancestor "$prev" "$target" || die "$CHECKOUT has commits its upstream lacks"

  trap finish EXIT
  trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 141' PIPE; trap 'exit 143' TERM
  work=$(mktemp -d /var/tmp/tidemark-deploy.XXXXXX)
  say "building ${target:0:7} (${prev:0:7} is running)"
  git -C "$CHECKOUT" worktree add --quiet --detach "$work/src" "$target"
  sync_venv "$work/src"
  "$work/src/scripts/build-ui.sh" >"$work/build.log" 2>&1 || { tail -n 30 "$work/build.log"; die "the app build failed"; }
  plan=$(migrate "$work/src" --list --json)
  data=$(realpath -m "$(jq -r .data_dir <<<"$plan")")

  if pending; then
    say "pending steps: $(jq -r '[.pending[].id] | join(", ")' <<<"$plan")"
    conflicts=$(list_conflicts)
    pause_syncthing
  fi
  backup=$STATE/backups/$(date +%Y-%m-%dT%H-%M-%S)
  mkdir -p "$STATE/backups"
  mkdir "$backup"
  if [[ -d $DIST ]]; then cp -a "$DIST" "$backup/dist"; fi
  stopped=true
  echo "$prev" >"$backup/commit"
  service stop
  git -C "$CHECKOUT" merge --quiet --ff-only "$target"
  sync_venv "$CHECKOUT"
  swap_dist "$work/src/apps/ui/dist" old

  if [[ -e $data/items.json ]]; then cp -a "$data/items.json" "$backup/"; fi
  if pending; then
    plan=$(migrate "$CHECKOUT" --list --json)  # again: a page may have come since, and the steps now run from here
    back_up
    migrating=true
    touch "$backup/steps-started"
    migrate "$CHECKOUT"
  fi
  service start
  healthy || die "no 200 from http://127.0.0.1:$PORT/api/items within $WAIT s"
  stopped=false
  echo "deployed $target" >"$backup/outcome"
  if [[ -n $unfinished ]]; then
    while read -r b; do echo "a later deploy went on from there: $backup" >"$b/outcome"; done <<<"$unfinished"
  fi
  say "${target:0:7} answers on port $PORT; backup: $backup"
}

main "$@"  # one function, read whole before it runs: the switch replaces this file
