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

# Link agent config files into directory-mounted paths so edits & /reload sync live
mkdir -p "$HOME/.pi/agent" "$HOME/.config/opencode"
ln -sfn "$HOME/dotfiles/pi/settings.json" "$HOME/.pi/agent/settings.json"
ln -sfn "$HOME/dotfiles/pi/keybindings.json" "$HOME/.pi/agent/keybindings.json"
ln -sfn "$HOME/.pi/agent/generated/AGENTS.md" "$HOME/.pi/agent/AGENTS.md"
ln -sfn "$HOME/.pi/agent/generated/mcp.json" "$HOME/.pi/agent/mcp.json"
ln -sfn "$HOME/.config/opencode/generated/AGENTS.md" "$HOME/.config/opencode/AGENTS.md"
ln -sfn "$HOME/.config/opencode/generated/opencode.json" "$HOME/.config/opencode/opencode.json"

# Claude Code: same links as claude/setup.sh, without mounting host ~/.claude
mkdir -p "$HOME/.claude/rules"
ln -sfn "$HOME/dotfiles/claude/settings.json" "$HOME/.claude/settings.json"
ln -sfn "$HOME/dotfiles/claude/keybindings.json" "$HOME/.claude/keybindings.json"
ln -sfn "$HOME/dotfiles/agents/skills" "$HOME/.claude/skills"
ln -sfn "$HOME/.config/agents/GUIDELINES.md" "$HOME/.claude/rules/guidelines.md"
if [ -f "$HOME/.config/agents/GUIDELINES.local.md" ]; then
	ln -sfn "$HOME/.config/agents/GUIDELINES.local.md" "$HOME/.claude/rules/local.md"
fi
if [ -f "$HOME/dotfiles/claude/merge_mcp.py" ]; then
	python3 "$HOME/dotfiles/claude/merge_mcp.py" "$HOME/.config/agents/mcp.json" "$HOME/.claude.json" ||
		echo "Warning: could not merge MCP servers into ~/.claude.json" >&2
fi

# Configure non-interactive git credential helper using GH_TOKEN placeholder
git config --global credential.helper '!f() { echo "username=x-access-token"; echo "password=${GH_TOKEN:-placeholder}"; }; f'
if [ -f "$HOME/dotfiles/git/gitignore_global" ]; then
	git config --global core.excludesfile "$HOME/dotfiles/git/gitignore_global"
fi

exec "$@"
