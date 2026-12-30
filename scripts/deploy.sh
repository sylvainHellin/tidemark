#!/usr/bin/env bash
# Deploy the upstream main to the running service. Runs on the home server:
#
#   ssh homeserver code/side-projects/tidemark/scripts/deploy.sh
#
# The new version is fetched and built in a temporary worktree while the old service runs untouched: the service reads
# template/ and apps/ui/dist from its checkout on every request, so pulling there first would mix the two versions.
# Then: stop, switch the checkout and dist, run the pending `tidemark migrate` steps, start, check /api/items.
# Without pending steps, a failure or signal after the stop puts back the commit and dist and starts the service again.
# With pending steps it puts back nothing: the service stays stopped, and paused stay the Syncthing folders holding the
# files, until an operator has run the backup's restore.sh or deploys on from there. Migrations run supervised.
#
# Backups: $TIDEMARK_STATE/backups/<timestamp>/ (dist and items.json; with pending steps all of _data and every file they
# list; `commit`, the one that ran before; `steps-started`, when the backup was complete and the steps began;
# `restore.sh`, the commands to go back; `outcome`, once the deploy or its way back is complete). The next run stops at
# one without an outcome unless TIDEMARK_PROCEED=1, and the unit (ExecCondition in the dotfiles) does not start then,
# after a reboot for instance, unless a deploy holds deploy.lock.
# A test setup sets every variable below; the unit must run the checkout on the port, or nothing happens.
set -euo pipefail

CHECKOUT=${TIDEMARK_CHECKOUT:-$HOME/code/side-projects/tidemark}
UNIT=${TIDEMARK_UNIT:-tidemark.service}
PORT=${TIDEMARK_PORT:-8095}
STATE=${TIDEMARK_STATE:-$HOME/.local/state/tidemark}
WAIT=${TIDEMARK_WAIT:-20}  # seconds the started service has to answer
SYNCTHING=${SYNCTHING_CONFIG:-$HOME/.local/state/syncthing/config.xml}
PROCEED=${TIDEMARK_PROCEED:-}  # 1: the operator restored or accepted the files an unfinished deploy left; go on
export TIDEMARK_CONFIG=${TIDEMARK_CONFIG:-$HOME/.config/tidemark/config.toml}  # names the data folder and the roots

DIST=$CHECKOUT/apps/ui/dist
PAUSED=$STATE/syncthing-paused  # the folder ids to resume
work='' prev='' backup='' data='' plan='' conflicts='' doing=''
unfinished=''  # the backups without an outcome; while there is one, a failed deploy resumes no folder
stopped=false supervised=false deployed=false

say() { echo "deploy: $*"; }
die() { say "$*" >&2; exit 1; }
service() { systemctl --user "$1" "$UNIT"; }
sync_venv() { uv sync --quiet --no-dev --frozen --project "$1"; }
read_plan() {  # <checkout>: the pending steps, with every path resolved; the lists below hold one path per line
  plan=$(migrate "$1" --list --json)
  jq -e '[.data_dir, .roots[], .pending[].files[]] | all(contains("\n") | not)' <<<"$plan" >/dev/null ||
    die "the steps or the roots name a path with a newline, which this script cannot back up"
}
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

syncthing_folders() {  # <id> <tab> <paused> <tab> <resolved path> of every folder
  local id paused path
  syncthing GET config/folders | jq -r '.[] | "\(.id)\t\(.paused)\t\(.path)"' | while IFS=$'\t' read -r id paused path; do
    printf '%s\t%s\t%s\n' "$id" "$paused" "$(realpath -m "${path/#\~/$HOME}")"
  done
}

check_state_folder() {  # a backup in a folder that Syncthing carries would be sent to the Mac, and changed from there
  local folders state id path
  folders=$(syncthing_folders) || die "Syncthing does not answer: cannot tell whether $STATE is outside its folders"
  while read -r state; do
    while IFS=$'\t' read -r id _ path; do
      if [[ -n $path && $state/ == "${path%/}"/* ]]; then die "$state is in the Syncthing folder $id"; fi
    done <<<"$folders"
  done <<<"$(realpath -m "$STATE" "$STATE/backups")"
}

list_conflicts() {
  jq -r '.roots[], .data_dir' <<<"$plan" | while read -r dir; do find "$dir/" -name '*.sync-conflict-*' 2>/dev/null || true; done | LC_ALL=C sort -u
}

pause_syncthing() {  # the folders that hold, or lie in, a served root, _data or a file to write
  local folders wants id paused path want
  folders=$(syncthing_folders)
  wants=$(jq -r '.roots[], .data_dir, .pending[].files[]' <<<"$plan")
  while IFS=$'\t' read -r id paused path; do
    if [[ $paused == true ]]; then continue; fi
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
  local id end new
  while read -r id; do
    if ! syncthing PATCH "config/folders/$id" '{"paused": false}' ||
      ! syncthing GET "config/folders/$id" | jq -e '.paused == false' >/dev/null; then
      say "Syncthing folder $id did not resume: do it by hand, or deploy again"
      continue
    fi
    grep -vxF -e "$id" "$PAUSED" >"$PAUSED.new" || true  # only now: a kill before this line leaves the id to the next run
    mv "$PAUSED.new" "$PAUSED"
    say "Syncthing folder $id resumed"
    syncthing POST "db/scan?folder=$id" || say "Syncthing folder $id: the scan failed"
    end=$((SECONDS + 60))
    until syncthing GET "db/status?folder=$id" | jq -e '.state == "idle" and .needTotalItems == 0' >/dev/null; do
      if ((SECONDS > end)); then say "Syncthing folder $id is still syncing: look for new conflicts later"; break; fi
      sleep 1
    done
  done <<<"$(sort -u "$PAUSED")"
  if [[ ! -s $PAUSED ]]; then unlink "$PAUSED"; fi
  new=$(LC_ALL=C comm -13 <(echo "$conflicts") <(list_conflicts))  # comm rejects what sort -u orders by the locale
  if [[ -n $new ]]; then say "NEW SYNC CONFLICTS:"; echo "$new"; fi
}

# ---------- data ----------

back_up() {  # _data and every file the steps write; the ones they may create are listed for the operator
  local files f
  if [[ -d $data ]]; then cp -a "$data" "$backup/_data"; else mkdir "$backup/_data"; fi
  mkdir "$backup/files"
  touch "$backup/written" "$backup/created"
  files=$(jq -r '.pending[].files[]' <<<"$plan" | sort -u)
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

write_restore() {  # restore.sh, for the operator. It may run twice, and refuses when it was cut off.
  {
    cat <<'END'
[[ $(tail -n 1 "$0") == "# complete" ]] || { echo "$0 was cut off: nothing done" >&2; exit 1; }
END
    printf 'set -euo pipefail\nbackup=%q data=%q checkout=%q unit=%q paused=%q\nearlier=%q  # unfinished backups\n' \
      "$backup" "$data" "$CHECKOUT" "$UNIT" "$PAUSED" "$unfinished"
    cat <<'END'
systemctl --user stop "$unit"
rm -f "$backup/outcome"
replaced=$(mktemp -d "$backup/replaced.XXXXXX")
echo "what this run replaces moves to $replaced"
put_back() {  # <path in the backup> <where it goes>
  if [[ -e $replaced/$1 ]]; then return; fi  # put back already, in this run
  mkdir -p "$(dirname "$replaced/$1")" "$(dirname "$2")"
  if [[ -e $2 || -L $2 ]]; then mv "$2" "$replaced/$1"; fi
  cp -aT "$backup/$1" "$2"
}
if [[ -e $backup/steps-started ]]; then  # else the data is as it was
  put_back _data "$data"
  while read -r f; do put_back "files$f" "$f"; done <"$backup/written"
  echo "the steps may have created these files; look at each before you delete it:"; cat "$backup/created"
fi
git -C "$checkout" reset --keep "$(<"$backup/commit")"
uv sync --no-dev --frozen --project "$checkout"
if [[ -d $backup/dist ]]; then put_back dist "$checkout/apps/ui/dist"; fi
echo "restored by restore.sh" >"$backup/outcome"  # before the start, which the unit refuses without it
if [[ -n $earlier ]]; then
  echo "an earlier deploy was unfinished too: the service stays stopped and Syncthing paused"
else
  systemctl --user start "$unit"
  if [[ -e $paused ]]; then
    while read -r id; do syncthing cli config folders "$id" paused set false </dev/null; done <"$paused"
    mv "$paused" "$backup/"
  fi
fi
# complete
END
  } >"$backup/restore.sh"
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

# ---------- after a failure ----------

wait_for_operator() {
  local b
  service stop || say "$UNIT DID NOT STOP"
  say "FAILED $doing. Nothing was put back or deleted: $UNIT stays stopped and the Syncthing folders paused."
  say "backup: $backup ($prev ran before)"
  say "to go back, run: bash $backup/restore.sh"
  if [[ -n $unfinished ]]; then
    while read -r b; do say "then that of the earlier unfinished backup: $b"; done < <(sort -r <<<"$unfinished")
  fi
  say "to go on from the files as they are, deploy again with TIDEMARK_PROCEED=1. restore.sh does this:"
  cat "$backup/restore.sh"
  unfinished=$backup
}

roll_back() {
  say "rolling back to ${prev:0:7}"
  service stop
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
  if $stopped && $supervised; then
    wait_for_operator >&2
  elif ((code)) && ! $deployed; then
    if $stopped; then roll_back; fi
    say "FAILED, nothing deployed" >&2
  fi
  if [[ -s $PAUSED ]] && { ((code == 0)) || [[ -z $unfinished ]]; }; then resume_syncthing; fi
  if [[ -n $work ]]; then
    git -C "$CHECKOUT" worktree remove --force "$work/src"
    rm -rf "$work"
  fi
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
  [[ $PROCEED == 1 ]] || die "nothing done: go back with the restore.sh in the backup, or keep the files as they are and run with TIDEMARK_PROCEED=1 (README, Deploy)"
}

pending() { [[ $(jq '.pending | length' <<<"$plan") != 0 ]]; }

main() {
  local tool start target b
  for tool in systemctl jq flock curl uv pnpm; do
    command -v "$tool" >/dev/null || die "$tool is missing (this runs on the home server)"
  done
  start=$(systemctl --user show -p ExecStart --value "$UNIT")
  [[ $start == *" --project $CHECKOUT "* && $start == *" --port $PORT "* ]] || die "$UNIT does not run $CHECKOUT on port $PORT"
  check_state_folder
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
  read_plan "$work/src"
  data=$(jq -r .data_dir <<<"$plan")

  if pending; then
    say "pending steps: $(jq -r '[.pending[].id] | join(", ")' <<<"$plan")"
    conflicts=$(list_conflicts)
    pause_syncthing
  fi
  if pending || [[ -n $unfinished ]]; then supervised=true; fi  # the files may be those of an unfinished migration
  backup=$STATE/backups/$(date +%Y-%m-%dT%H-%M-%S)
  mkdir -p "$STATE/backups"
  mkdir "$backup"
  if [[ -d $DIST ]]; then cp -a "$DIST" "$backup/dist"; fi
  write_restore
  doing="stopping the service"
  stopped=true
  echo "$prev" >"$backup/commit"
  service stop
  doing="switching the checkout to ${target:0:7}"
  git -C "$CHECKOUT" merge --quiet --ff-only "$target"
  sync_venv "$CHECKOUT"
  swap_dist "$work/src/apps/ui/dist" old

  doing="backing up the data"
  if [[ -e $data/items.json ]]; then cp -a "$data/items.json" "$backup/"; fi
  if pending; then
    read_plan "$CHECKOUT"  # again: a page may have come since, and the steps now run from here
    back_up
    touch "$backup/steps-started"
    doing="running the migrate steps"
    migrate "$CHECKOUT"
  fi
  doing="starting the service"
  service start
  doing="waiting for the new version to answer"
  healthy || die "no 200 from http://127.0.0.1:$PORT/api/items within $WAIT s"
  trap '' INT TERM HUP PIPE  # it is deployed: no signal, nor a closed ssh connection, changes that
  stopped=false deployed=true
  echo "deployed $target" >"$backup/outcome"
  if [[ -n $unfinished ]]; then
    while read -r b; do echo "a later deploy went on from there: $backup" >"$b/outcome"; done <<<"$unfinished"
  fi
  say "${target:0:7} answers on port $PORT; backup: $backup" || true
}

main "$@"  # one function, read whole before it runs: the switch replaces this file
