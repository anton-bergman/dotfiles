#!/bin/bash
set -e
DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$DOTFILES_DIR/lib/utils.sh"
ensure_base_ready

# --- Zsh Plugins ---
PLUGIN_DIR="$DOTFILES_DIR/zsh/plugins"
mkdir -p "$PLUGIN_DIR"

clone_or_pull "https://github.com/zsh-users/zsh-autosuggestions.git" "$PLUGIN_DIR/zsh-autosuggestions"
clone_or_pull "https://github.com/zsh-users/zsh-syntax-highlighting.git" "$PLUGIN_DIR/zsh-syntax-highlighting"
clone_or_pull "https://github.com/zsh-users/zsh-completions.git" "$PLUGIN_DIR/zsh-completions"

# --- Hack Nerd Font (Linux; no native apt/pacman package) ---
if [ "$IS_LINUX" = true ] && ! font_installed "Hack"; then
	log_action "Installing" "Hack Nerd Font (nerd-fonts release)"
	font_dir="$HOME/.local/share/fonts/Hack"
	tmp="$(mktemp -d)"
	mkdir -p "$font_dir"
	curl -fsSL "https://github.com/ryanoasis/nerd-fonts/releases/download/v3.5.1/Hack.zip" -o "$tmp/Hack.zip"
	python3 -m zipfile -e "$tmp/Hack.zip" "$font_dir"
	rm -rf "$tmp"
	if command_exists fc-cache; then
		fc-cache -f
	fi
fi

# --- Configurations Linking ---
link_file "$DOTFILES_DIR/zsh/zshrc" "$HOME/.zshrc"

# Optional local overrides (graceful degradation)
if [ -f "$DOTFILES_DIR/zsh/zshrc.local" ]; then
	link_file "$DOTFILES_DIR/zsh/zshrc.local" "$HOME/.zshrc.local"
fi

link_file "$DOTFILES_DIR/vim/vimrc" "$HOME/.vimrc"
link_file "$DOTFILES_DIR/starship/starship.toml" "$HOME/.config/starship.toml"
