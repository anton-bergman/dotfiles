#!/bin/bash
set -euo pipefail

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$DOTFILES_DIR/lib/utils.sh"

RUMDL_CONFIG_DIR="$HOME/.config/rumdl"
mkdir -p "$RUMDL_CONFIG_DIR"

link_file "$DOTFILES_DIR/core/rumdl.toml" "$RUMDL_CONFIG_DIR/rumdl.toml"
