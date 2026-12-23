#!/usr/bin/env bash
set -euo pipefail

cid=$(docker run --detach --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  --tmpfs /tmp --tmpfs /data:uid=10001,gid=10001 -p 127.0.0.1::8000 "$IMAGE")
trap 'docker logs "$cid"; docker rm -f "$cid" >/dev/null' EXIT
url="http://$(docker port "$cid" 8000/tcp)"
# Docker can accept the TCP connection before Uvicorn is listening, then reset it.
health=$(curl -fsS --max-time 3 --retry 25 --retry-all-errors --retry-max-time 30 --retry-delay 1 "$url/healthz")
jq -e '.status == "ok"' <<<"$health"
curl -fsS "$url/" | grep -q Open3DModeling
asset=$(curl -fsS "$url/" | grep -oE '/assets/[^" ]+\.js')
curl -fsS "$url$asset" -o /dev/null
for prompt in 'build a drywall patch clip' 'make a cable clip for an 8 mm cable' 'make a 40 mm wide right-angle mounting bracket'; do
  model=$(jq -nc --arg prompt "$prompt" '{prompt:$prompt}' |
    curl -fsS -H 'Content-Type: application/json' --data-binary @- "$url/api/design")
  for file in $(jq -er '.files[]' <<<"$model"); do
    curl -fsS "$url$file" -o /dev/null
  done
done
