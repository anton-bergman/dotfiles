#!/bin/bash
set -e
DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=../lib/utils.sh
source "$DOTFILES_DIR/lib/utils.sh"
ensure_base_ready

CONFIG_SRC="$DOTFILES_DIR/lazygit/config.yml"

if [ "$IS_MAC" = true ]; then
	MAC_DIR="$HOME/Library/Application Support/lazygit"
	mkdir -p "$MAC_DIR"
	link_file "$CONFIG_SRC" "$MAC_DIR/config.yml"

	# Dual-link to XDG directory for CLI/Neovim compatibility
	XDG_DIR="$HOME/.config/lazygit"
	mkdir -p "$XDG_DIR"
	link_file "$CONFIG_SRC" "$XDG_DIR/config.yml"
else
	LINUX_DIR="$HOME/.config/lazygit"
	mkdir -p "$LINUX_DIR"
	link_file "$CONFIG_SRC" "$LINUX_DIR/config.yml"
fi
