#!/bin/bash
set -e
DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$DOTFILES_DIR/lib/utils.sh"
ensure_base_ready

# Install ghostty on apt-based Linux when the package exists (Ubuntu 26.04+)
if [ "$IS_LINUX" = true ] && ! command_exists ghostty && command_exists apt-get && apt-cache show ghostty >/dev/null 2>&1; then
	run_task "Install ghostty (apt)" sudo apt-get install -y ghostty
fi

if [ "$IS_MAC" = true ]; then
	GHOSTTY_CONFIG_DIR="$HOME/Library/Application Support/com.mitchellh.ghostty"
else
	GHOSTTY_CONFIG_DIR="$HOME/.config/ghostty"
fi

link_file "$DOTFILES_DIR/ghostty/config.toml" "$GHOSTTY_CONFIG_DIR/config"
