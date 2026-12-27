FROM node:22-trixie-slim
ENV DEBIAN_FRONTEND=noninteractive

# Tools & runtimes
#
# Add a tool, then run `sandbox rebuild`:
#   - system package -> add to the `apt` list below
#   - node/npm tool  -> add to the `npm install -g` line below
#   - python tool    -> add a `uv tool install` line below
#   - standalone bin -> add a download block (like AWS CLI) below

# System packages (apt)
RUN apt-get update \
	&& apt-get install -y --no-install-recommends \
	build-essential \
	make \
	file \
	ca-certificates \
	curl \
	git \
	htop \
	procps \
	jq \
	less \
	ripgrep \
	unzip \
	wget \
	xz-utils \
	python3 \
	python3-pip \
	python3-venv \
	python3-numpy \
	python3-pandas \
	python3-pydantic \
	python3-pytest \
	python3-matplotlib \
	python3-build \
	python3-wheel \
	sqlite3 \
	shellcheck \
	neovim \
	gnupg \
	&& mkdir -p -m 755 /etc/apt/keyrings \
	&& curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
	&& chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
	&& echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
	&& apt-get update \
	&& apt-get install -y --no-install-recommends gh \
	&& rm -rf /var/lib/apt/lists/*

# Standalone binaries (curl)
RUN ARCH="$(uname -m)" \
	&& curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-${ARCH}.zip" -o /tmp/awscliv2.zip \
	&& unzip -q /tmp/awscliv2.zip -d /tmp \
	&& /tmp/aws/install \
	&& rm -rf /tmp/aws /tmp/awscliv2.zip

# Python tools (uv)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
RUN UV_TOOL_DIR=/opt/uv/tools UV_TOOL_BIN_DIR=/usr/local/bin uv tool install poetry \
	&& UV_TOOL_DIR=/opt/uv/tools UV_TOOL_BIN_DIR=/usr/local/bin uv tool install ruff \
	&& UV_TOOL_DIR=/opt/uv/tools UV_TOOL_BIN_DIR=/usr/local/bin uv tool install black

# Node global tools (npm)
RUN npm install -g oxfmt oxlint @johnnymorganz/stylua-bin @earendil-works/pi-coding-agent @anthropic-ai/claude-code bun \
	&& npm cache clean --force

# Rename UID 1000 user 'node' -> ${USER_NAME} with HOME=${USER_HOME} to match host paths
ARG USER_NAME=anton
ARG USER_HOME=/Users/anton
ARG USER_UID=1000
ARG USER_GID=1000

RUN mkdir -p "$(dirname "${USER_HOME}")" \
	&& if [ "${USER_GID}" != "1000" ]; then groupmod -o -g "${USER_GID}" node; fi \
	&& if [ "${USER_UID}" != "1000" ]; then usermod -o -u "${USER_UID}" node; fi \
	&& groupmod -n "${USER_NAME}" node \
	&& usermod -l "${USER_NAME}" -d "${USER_HOME}" -m node \
	&& mkdir -p "${USER_HOME}/.local/bin" "${USER_HOME}/.cache" "${USER_HOME}/.pi/agent" "${USER_HOME}/.config/opencode" "${USER_HOME}/.aws" \
	&& chown -R "${USER_NAME}:${USER_NAME}" "${USER_HOME}"

# Tiny mise shim so pi's npmCommand ("mise exec node@lts -- npm") works inside container
RUN printf '%s\n' \
	'#!/bin/sh' \
	'if [ "${1:-}" = "exec" ]; then' \
	'  shift' \
	'  while [ $# -gt 0 ] && [ "$1" != "--" ]; do shift; done' \
	'  [ "${1:-}" = "--" ] && shift' \
	'  exec "$@"' \
	'fi' \
	'exec "$@"' > /usr/local/bin/mise \
	&& chmod +x /usr/local/bin/mise

# Install OpenCode as ${USER_NAME}
USER ${USER_NAME}
ENV HOME=${USER_HOME} \
	NPM_CONFIG_PREFIX=${USER_HOME}/.local \
	UV_TOOL_BIN_DIR=${USER_HOME}/.local/bin \
	PATH="${USER_HOME}/.local/bin:${USER_HOME}/.opencode/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

RUN curl -fsSL https://opencode.ai/v2/install | bash

# Pre-install npm packages declared in pi/settings.json
RUN pi install npm:@gotgenes/pi-permission-system || true \
	&& pi install npm:pi-web-access || true

# Placeholder credentials & proxy environment (route-specific placeholders injected via compose)
ENV GH_TOKEN=placeholder \
	AWS_ACCESS_KEY_ID=profile:default \
	AWS_SECRET_ACCESS_KEY=placeholder \
	AWS_SESSION_TOKEN=placeholder \
	AWS_DEFAULT_REGION=eu-north-1 \
	HTTP_PROXY=http://gateway:8080 \
	HTTPS_PROXY=http://gateway:8080 \
	NO_PROXY=127.0.0.1,localhost \
	UV_PROJECT_ENVIRONMENT=.venv-linux \
	DISABLE_AUTOUPDATER=1 \
	DISABLE_TELEMETRY=1 \
	NODE_EXTRA_CA_CERTS=/tmp/sandbox-ca-bundle.crt \
	REQUESTS_CA_BUNDLE=/tmp/sandbox-ca-bundle.crt \
	SSL_CERT_FILE=/tmp/sandbox-ca-bundle.crt \
	AWS_CA_BUNDLE=/tmp/sandbox-ca-bundle.crt \
	CURL_CA_BUNDLE=/tmp/sandbox-ca-bundle.crt \
	GIT_SSL_CAINFO=/tmp/sandbox-ca-bundle.crt

COPY --chown=${USER_UID}:${USER_GID} entrypoint.sh /usr/local/bin/sandbox-entrypoint.sh
RUN chmod +x /usr/local/bin/sandbox-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/sandbox-entrypoint.sh"]
CMD ["sleep", "infinity"]
