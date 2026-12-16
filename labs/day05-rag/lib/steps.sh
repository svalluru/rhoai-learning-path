#!/usr/bin/env bash
# Step helpers for long-running commands, on top of common/lib.sh's step/step_sh.
# (Candidates to move into common/lib.sh; copies live in day05-rag/lib and day06-advanced-data/lib.)

# pf_step <title> <why> <namespace> <svc|kind/name> <local:remote>
# KServe predictor Services are headless: `oc port-forward svc/<isvc>-predictor X:80` fails
# ("connect: connection refused" on pod port 80). Pass deploy/<isvc>-predictor with the
# container port (8080) for those; plain names are treated as svc/<name>.
#   prepare: prints the port-forward for a second terminal.  auto: starts it in the background,
#   waits until the port answers, and kills it when the script exits.
PF_PIDS=()
pf_step() {
  local title="$1" why="$2" ns="$3" svc="$4" ports="$5" target
  if [[ "$svc" == */* ]]; then target="$svc"; else target="svc/$svc"; fi
  if [[ "$AUTO" == 1 ]]; then
    STEP_N=$((STEP_N + 1)); log "step ${STEP_N}: ${title}"
    oc port-forward -n "$ns" "$target" "$ports" >/dev/null 2>&1 &
    PF_PIDS+=("$!")
    trap 'for p in ${PF_PIDS[@]+"${PF_PIDS[@]}"}; do kill "$p" 2>/dev/null; done' EXIT
    local lp="${ports%%:*}" i
    for i in $(seq 30); do (exec 3<>"/dev/tcp/127.0.0.1/$lp") 2>/dev/null && return 0; sleep 1; done
    warn "port-forward to $ns/$svc on :$lp did not come up"
  else
    step_sh "$title (separate terminal, leave running)" "$why" "oc port-forward -n $ns $target $ports"
  fi
}

# watch_step <title> <why> <watch command to print> <condition command> <timeout s>
#   prepare: prints the watch command (Ctrl-C when done).  auto: polls the condition.
watch_step() {
  local title="$1" why="$2" watch="$3" cond="$4" timeout="$5"
  if [[ "$AUTO" == 1 ]]; then
    STEP_N=$((STEP_N + 1))
    wait_for "step ${STEP_N}: ${title}" "$timeout" bash -c "$cond"
  else
    step_sh "$title" "$why" "$watch"
  fi
}
