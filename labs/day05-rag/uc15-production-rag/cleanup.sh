#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
UC="$(cd "$(dirname "$0")" && pwd)"
require_login
for f in "$UC"/manifests/0[12]*.yaml; do render_tpl "$f" | oc delete --ignore-not-found -f -; done
