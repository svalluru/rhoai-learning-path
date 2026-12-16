#!/usr/bin/env bash
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
require_login
oc delete nemoguardrails guardrails -n "$NS_GUARDRAILS" --ignore-not-found
oc delete deploy,svc,networkpolicy -l app=guardrails -n "$NS_GUARDRAILS" --ignore-not-found
oc delete cm -l nemo-guardrails-config=true -n "$NS_GUARDRAILS" --ignore-not-found
