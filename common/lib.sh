#!/usr/bin/env bash
# Helper functions for lab scripts. Usage at top of a script:
#   source "$(git rev-parse --show-toplevel 2>/dev/null || cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
set -euo pipefail

if [[ -n "${BASH_SOURCE[0]:-}" ]]; then _LIB_SRC="${BASH_SOURCE[0]}"
elif [[ -n "${ZSH_VERSION:-}" ]]; then _LIB_SRC="$(eval 'echo ${(%):-%x}')"
else _LIB_SRC="./common/lib.sh"; fi
REPO_ROOT="$(cd "$(dirname "$_LIB_SRC")/.." && pwd)"
export REPO_ROOT
# shellcheck disable=SC1091
source "${REPO_ROOT}/common/env.sh"

log()  { printf '\033[1;34m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
ok()   { printf '\033[1;32m[ OK ]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }

require_cmd() { for c in "$@"; do command -v "$c" >/dev/null 2>&1 || die "missing command: $c"; done; }

require_login() {
  require_cmd oc
  oc whoami >/dev/null 2>&1 || die "not logged in to OpenShift (oc login ...)"
}

ensure_ns() {
  local ns="$1"
  oc get ns "$ns" >/dev/null 2>&1 || oc new-project "$ns" >/dev/null
  # Make the namespace visible in the OpenShift AI dashboard.
  oc label ns "$ns" opendatahub.io/dashboard=true --overwrite >/dev/null
}

# Apply a manifest (file or directory) after substituting ${VARS} from env.sh.
# Only variables that are exported are substituted; others are left untouched.
apply_tpl() {
  require_cmd envsubst
  local target="$1"; shift || true
  local vars
  vars="$(env | cut -d= -f1 | sed 's/^/$/' | tr '\n' ' ')"
  if [[ -d "$target" ]]; then
    find "$target" -maxdepth 1 -name '*.yaml' | sort | while read -r f; do
      envsubst "$vars" < "$f" | oc apply "$@" -f -
    done
  else
    envsubst "$vars" < "$target" | oc apply "$@" -f -
  fi
}

# Render a template to stdout (for dry runs / review).
render_tpl() { local vars; vars="$(env | cut -d= -f1 | sed 's/^/$/' | tr '\n' ' ')"; envsubst "$vars" < "$1"; }

# wait_for <description> <timeout-seconds> <command...>
wait_for() {
  local desc="$1" timeout="$2"; shift 2
  local start=$SECONDS
  log "waiting for: $desc (timeout ${timeout}s)"
  until "$@" >/dev/null 2>&1; do
    (( SECONDS - start > timeout )) && die "timed out waiting for: $desc"
    sleep 5
  done
  ok "$desc"
}

csv_succeeded() {  # csv_succeeded <namespace> <name-prefix>
  oc get csv -n "$1" -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.phase}{"\n"}{end}' \
    | grep "^$2" | grep -q Succeeded
}

isvc_ready() {  # isvc_ready <namespace> <name>
  [[ "$(oc get inferenceservice "$2" -n "$1" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)" == "True" ]]
}

route_host() { oc get route "$2" -n "$1" -o jsonpath='{.spec.host}'; }

# Python venv shared by all lab scripts.
py_env() {
  local venv="${REPO_ROOT}/.venv"
  if [[ ! -d "$venv" ]]; then
    python3 -m venv "$venv"
    "$venv/bin/pip" install -q --upgrade pip
    "$venv/bin/pip" install -q -r "${REPO_ROOT}/requirements-labs.txt"
  fi
  # shellcheck disable=SC1091
  source "$venv/bin/activate"
}

# ---- cluster-adaptive helpers ----------------------------------------------------
is_sno() { [[ "${CLUSTER_PROFILE:-}" == sno ]]; }

# need_capability <HAS_FLAG> <what it is> <how to get it>  -> exits with guidance if missing
need_capability() {
  local flag="$1" what="$2" how="$3"
  [[ "${!flag:-false}" == true ]] && return 0
  die "$what is not installed on this cluster ($flag=false). $how  Then re-run common/detect-cluster.sh."
}

# Optional capability: warn and return 1 so callers can skip a section.
have_capability() {
  local flag="$1" what="$2"
  [[ "${!flag:-false}" == true ]] && return 0
  warn "$what not installed ($flag=false) - skipping that part"; return 1
}

# Secret `remote-llm` with the remote MaaS endpoint, for in-cluster workloads (agents,
# guardrails, eval jobs, prod app). Keys: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, REASONING_MODEL.
ensure_remote_llm_secret() {
  local ns="$1"
  [[ -n "${REMOTE_LLM_BASE_URL:-}" && -n "${REMOTE_LLM_API_KEY:-}" ]] \
    || die "remote LLM not configured: set VLLM_URL and VLLM_API_TOKEN in .env"
  oc create secret generic remote-llm -n "$ns" \
    --from-literal=LLM_BASE_URL="$REMOTE_LLM_BASE_URL" \
    --from-literal=LLM_API_KEY="$REMOTE_LLM_API_KEY" \
    --from-literal=LLM_MODEL="$REMOTE_TOOL_MODEL" \
    --from-literal=REASONING_MODEL="$REMOTE_REASONING_MODEL" \
    --dry-run=client -o yaml | oc apply --server-side --force-conflicts --field-manager=lab-secrets -f - >/dev/null
}

# Host of the remote endpoint (for NetworkPolicy/egress notes).
remote_llm_host() { sed -E 's#^https?://([^/:]+).*#\1#' <<<"${REMOTE_LLM_BASE_URL:-}"; }

# GPUs not yet requested by any pod.
gpus_free() {
  local used
  used="$(oc get pods -A -o json | jq '[.items[] | select(.status.phase=="Running" or .status.phase=="Pending") | .spec.containers[].resources.limits["nvidia.com/gpu"] // "0" | tonumber] | add // 0')"
  echo $(( ${GPU_COUNT:-0} - used ))
}

# require_gpus <n> <lab>  -> fail early with a clear message instead of a Pending pod
require_gpus() {
  [[ "${SKIP_GPU_CHECK:-0}" == 1 ]] && return 0
  local n="$1" lab="$2" free
  free="$(gpus_free)"
  (( free >= n )) || die "$lab needs $n free GPU(s); $free free of ${GPU_COUNT}. Clean up an earlier lab (see README 'GPU budget') or set SKIP_GPU_CHECK=1."
}

# ---- prepare-then-manual workflow --------------------------------------------------
# Labs default to PREPARE mode: scripts do the config plumbing (namespaces, secrets from .env,
# rendering ${VARS}) and print the important steps for you to run by hand. `--auto` runs them.
#   lab_mode "$@"                  # sets AUTO=1 when --auto is passed (call once near the top)
#   render_dir <src_dir> [out_dir] # renders src/*.yaml -> <uc>/rendered/ (git-ignored); echoes out dir
#   step "<title>" "<why / what to watch>" <command...>   # prints in prepare mode, runs in --auto
AUTO="${AUTO:-0}"
STEP_N=0
lab_mode() {
  local a
  for a in "$@"; do [[ "$a" == "--auto" ]] && AUTO=1; done
  if [[ "$AUTO" == 1 ]]; then log "AUTO mode: running all steps"
  else log "PREPARE mode: config is done for you; run the steps below yourself (or re-run with --auto)"; fi
}

render_dir() {
  local src="$1" out="${2:-$(cd "$1/.." && pwd)/rendered}" f
  mkdir -p "$out"
  for f in "$src"/*.yaml; do
    [[ -e "$f" ]] || continue
    render_tpl "$f" > "$out/$(basename "$f")"
  done
  echo "$out"
}

step() {
  local title="$1" why="$2"; shift 2
  STEP_N=$((STEP_N + 1))
  if [[ "$AUTO" == 1 ]]; then
    log "step ${STEP_N}: ${title}"
    "$@"
  else
    printf '\n\033[1mStep %d: %s\033[0m\n' "$STEP_N" "$title"
    [[ -n "$why" ]] && printf '  %s\n' "$why" | fold -s -w 100 | sed '2,$s/^/  /'
    printf '  \033[36m$ %s\033[0m\n' "$(printf '%q ' "$@" | sed 's/ $//')"
  fi
}

# Print a free-form command (pipes, loops) without running it in prepare mode.
step_sh() {
  local title="$1" why="$2" cmd="$3"
  STEP_N=$((STEP_N + 1))
  if [[ "$AUTO" == 1 ]]; then log "step ${STEP_N}: ${title}"; bash -c "$cmd"
  else
    printf '\n\033[1mStep %d: %s\033[0m\n' "$STEP_N" "$title"
    [[ -n "$why" ]] && printf '  %s\n' "$why" | fold -s -w 100 | sed '2,$s/^/  /'
    printf '  \033[36m$ %s\033[0m\n' "$cmd"
  fi
}

# Path relative to the repo root, for printed commands (all printed steps assume `cd <repo root>`).
rel() { local p; p="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"; echo "${p#"$REPO_ROOT"/}"; }

# ---- long-running steps (shared; the per-day lib/steps.sh copies define the same functions) ----

# pf_step <title> <why> <namespace> <svc> <local:remote>
#   prepare: prints the port-forward for a second terminal.  auto: starts it in the background,
#   waits until the port answers, and kills it when the script exits.
PF_PIDS=()
pf_step() {
  local title="$1" why="$2" ns="$3" svc="$4" ports="$5"
  if [[ "$AUTO" == 1 ]]; then
    STEP_N=$((STEP_N + 1)); log "step ${STEP_N}: ${title}"
    local target="$svc"; [[ "$svc" == */* ]] || target="svc/$svc"
    oc port-forward -n "$ns" "$target" "$ports" >/dev/null 2>&1 &
    PF_PIDS+=("$!")
    trap 'for p in ${PF_PIDS[@]+"${PF_PIDS[@]}"}; do kill "$p" 2>/dev/null; done' EXIT
    local lp="${ports%%:*}" i
    for i in $(seq 30); do (exec 3<>"/dev/tcp/127.0.0.1/$lp") 2>/dev/null && return 0; sleep 1; done
    warn "port-forward to $ns/$svc on :$lp did not come up"
  else
    local target="$svc"; [[ "$svc" == */* ]] || target="svc/$svc"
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
