#!/bin/bash
set -euo pipefail

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$DOTFILES_DIR/lib/utils.sh"

SANDBOX_CONFIG_DIR="$HOME/.config/sandbox"
LOCAL_BIN_DIR="$HOME/.local/bin"

mkdir -p "$SANDBOX_CONFIG_DIR" "$LOCAL_BIN_DIR"

link_file "$DOTFILES_DIR/sandbox/bin/sandbox" "$LOCAL_BIN_DIR/sandbox"
chmod +x "$DOTFILES_DIR/sandbox/bin/sandbox"
chmod +x "$DOTFILES_DIR/sandbox/entrypoint.sh"

if [ ! -f "$SANDBOX_CONFIG_DIR/perimeter.conf" ]; then
	cp "$DOTFILES_DIR/sandbox/perimeter.conf.example" "$SANDBOX_CONFIG_DIR/perimeter.conf"
	log_action "Created" "$SANDBOX_CONFIG_DIR/perimeter.conf"
else
	log_action "Verified" "$SANDBOX_CONFIG_DIR/perimeter.conf (already exists)"
fi

if [ ! -f "$SANDBOX_CONFIG_DIR/aws_creds.json" ]; then
	printf '{}\n' >"$SANDBOX_CONFIG_DIR/aws_creds.json"
	chmod 600 "$SANDBOX_CONFIG_DIR/aws_creds.json"
fi
: >"$SANDBOX_CONFIG_DIR/empty"
