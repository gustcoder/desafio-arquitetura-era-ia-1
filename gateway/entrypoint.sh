#!/bin/sh
# Sobe o LiteLLM e, quando ele estiver no ar, cria as chaves virtuais de gateway/keys.json
# (sem passo manual). O healthcheck do serviço só fica verde depois disso.
set -e
rm -f /tmp/keys-ready
litellm "$@" &
pid=$!
trap 'kill -TERM $pid 2>/dev/null' TERM INT
python /gateway/bootstrap_keys.py
wait $pid
