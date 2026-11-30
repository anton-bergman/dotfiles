#!/bin/sh
set -eu

CA_SRC="/mitmproxy-ca/mitmproxy-ca-cert.pem"
CA_BUNDLE="/tmp/sandbox-ca-bundle.crt"

# Wait briefly for gateway to generate its CA cert on first boot
i=0
while [ ! -s "$CA_SRC" ] && [ "$i" -lt 30 ]; do
	i=$((i + 1))
	sleep 0.5
done

# Build combined CA bundle in /tmp (works as non-root with cap_drop: ALL)
if [ -s "$CA_SRC" ]; then
	cat /etc/ssl/certs/ca-certificates.crt "$CA_SRC" >"$CA_BUNDLE"
else
	cp /etc/ssl/certs/ca-certificates.crt "$CA_BUNDLE"
fi

# Configure non-interactive git credential helper using GH_TOKEN placeholder
git config --global credential.helper '!f() { echo "username=x-access-token"; echo "password=${GH_TOKEN:-placeholder}"; }; f'

exec "$@"
