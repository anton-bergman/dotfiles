#!/bin/bash
set -e
DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=../lib/utils.sh
source "$DOTFILES_DIR/lib/utils.sh"
ensure_base_ready

# --- Git Core Configurations ---
link_file "$DOTFILES_DIR/git/gitconfig" "$HOME/.gitconfig"
link_file "$DOTFILES_DIR/git/gitignore_global" "$HOME/.gitignore_global"

# --- Lazygit TUI Configuration ---
LAZYGIT_CONFIG="$DOTFILES_DIR/git/lazygit.yml"

if [ "$IS_MAC" = true ]; then
	MAC_DIR="$HOME/Library/Application Support/lazygit"
	mkdir -p "$MAC_DIR"
	link_file "$LAZYGIT_CONFIG" "$MAC_DIR/config.yml"

	# Dual-link to XDG directory for CLI/Neovim compatibility
	XDG_DIR="$HOME/.config/lazygit"
	mkdir -p "$XDG_DIR"
	link_file "$LAZYGIT_CONFIG" "$XDG_DIR/config.yml"
else
	LINUX_DIR="$HOME/.config/lazygit"
	mkdir -p "$LINUX_DIR"
	link_file "$LAZYGIT_CONFIG" "$LINUX_DIR/config.yml"
fi
