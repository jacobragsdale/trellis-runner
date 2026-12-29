#!/usr/bin/env bash
# Only use a disposable k3s cluster with the three offline images preloaded.
set -eu -o pipefail
cd "$(dirname "$0")/.."
: "${KUBECONFIG:?set the path for your disposable cluster}"
kube() { kubectl -n trellis-smoke "$@"; }
kube create namespace trellis-smoke
kube label namespace trellis-smoke pod-security.kubernetes.io/enforce=restricted
umask 077
mkdir -p .lab
pass=$(openssl rand -hex 24)
token=$(openssl rand -hex 24)
printf '%s' "$token" > .lab/token
printf '%s' "$pass" | kube create secret generic db-secret --from-file=password=/dev/stdin
printf 'RUNNER_OFFLINE_LAB=1\nDATABASE_URL=postgresql://postgres:%s@run-index/postgres\nRUNNER_USERS={"demo":"%s"}\n' "$pass" "$token" | kube create secret generic trellis-config --from-env-file=/dev/stdin
kube create configmap trellis-catalog --from-file=.lab/catalog.json
kube apply -f deploy/lab.yaml
kube wait --for=condition=Ready pod/run-index --timeout=100s
kube apply -f deploy/runner.yaml
kube rollout status deployment/trellis-runner --timeout=120s
