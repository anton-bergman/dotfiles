#!/bin/bash
set -e
DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=../lib/utils.sh
source "$DOTFILES_DIR/lib/utils.sh"
ensure_base_ready

# --- Lazydocker TUI Configuration ---
LAZYDOCKER_CONFIG="$DOTFILES_DIR/docker/lazydocker.yml"

if [ "$IS_MAC" = true ]; then
	MAC_DIR="$HOME/Library/Application Support/jesseduffield/lazydocker"
	mkdir -p "$MAC_DIR"
	link_file "$LAZYDOCKER_CONFIG" "$MAC_DIR/config.yml"

	# Dual-link to XDG directory for CLI compatibility
	XDG_DIR="$HOME/.config/lazydocker"
	mkdir -p "$XDG_DIR"
	link_file "$LAZYDOCKER_CONFIG" "$XDG_DIR/config.yml"
else
	LINUX_DIR="$HOME/.config/lazydocker"
	mkdir -p "$LINUX_DIR"
	link_file "$LAZYDOCKER_CONFIG" "$LINUX_DIR/config.yml"
fi

# --- Docker CLI Plugin Integration ---
CLI_PLUGINS_DIR="$HOME/.docker/cli-plugins"
mkdir -p "$CLI_PLUGINS_DIR"

# Clean up broken / dangling symlinks in plugins directory (e.g. from deleted Docker Desktop)
for link in "$CLI_PLUGINS_DIR"/*; do
	if [ -L "$link" ] && [ ! -e "$link" ]; then
		rm -f "$link"
	fi
done

# Symlink Docker plugins (compose, buildx)
MISE_SHIMS="$HOME/.local/share/mise/shims"
if [ -f "$MISE_SHIMS/docker-compose" ]; then
	link_file "$MISE_SHIMS/docker-compose" "$CLI_PLUGINS_DIR/docker-compose"
fi

# Buildx binary location via Mise
BUILDX_BIN=""
if [ -f "$MISE_SHIMS/docker-buildx" ]; then
	BUILDX_BIN="$MISE_SHIMS/docker-buildx"
elif command_exists mise; then
	BUILDX_DIR="$(mise where github:docker/buildx 2>/dev/null || true)"
	if [ -n "$BUILDX_DIR" ] && [ -d "$BUILDX_DIR" ]; then
		BUILDX_BIN="$(find "$BUILDX_DIR" -type f -perm +111 2>/dev/null | head -n 1 || true)"
	fi
fi

if [ -n "$BUILDX_BIN" ] && [ -f "$BUILDX_BIN" ]; then
	link_file "$BUILDX_BIN" "$CLI_PLUGINS_DIR/docker-buildx"
fi

# --- macOS Runtime Environment (Colima) Check ---
if [ "$IS_MAC" = true ] && command_exists colima; then
	if colima status >/dev/null 2>&1; then
		info "Colima container runtime is running"
	else
		warn "Colima VM is stopped. Start anytime via: colima start"
	fi
fi
