#!/bin/bash
set -e
DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$DOTFILES_DIR/lib/utils.sh"
ensure_base_ready

CLAUDE_CONFIG_DIR="$HOME/.claude"
mkdir -p "$CLAUDE_CONFIG_DIR"

# Ensure agents central directory is linked
link_file "$DOTFILES_DIR/agents" "$HOME/.config/agents"

# Link settings
link_file "$DOTFILES_DIR/claude/settings.json" "$CLAUDE_CONFIG_DIR/settings.json"

link_file "$DOTFILES_DIR/claude/keybindings.json" "$CLAUDE_CONFIG_DIR/keybindings.json"

# Link global instructions as user rules (no CLAUDE.md file needed)
if [ -L "$CLAUDE_CONFIG_DIR/CLAUDE.md" ]; then
	rm "$CLAUDE_CONFIG_DIR/CLAUDE.md"
fi
link_file "$HOME/.config/agents/GUIDELINES.md" "$CLAUDE_CONFIG_DIR/rules/guidelines.md"
if [ -f "$HOME/.config/agents/GUIDELINES.local.md" ]; then
	link_file "$HOME/.config/agents/GUIDELINES.local.md" "$CLAUDE_CONFIG_DIR/rules/local.md"
elif [ -L "$CLAUDE_CONFIG_DIR/rules/local.md" ]; then
	rm "$CLAUDE_CONFIG_DIR/rules/local.md"
fi

# Link skills directory from central hub
link_file "$DOTFILES_DIR/agents/skills" "$CLAUDE_CONFIG_DIR/skills"

# Link Agnostic Commands to Claude commands
if [ -d "$DOTFILES_DIR/agents/commands" ]; then
	for cmd in "$DOTFILES_DIR/agents/commands"/*.md; do
		if [ -e "$cmd" ]; then
			link_file "$cmd" "$CLAUDE_CONFIG_DIR/commands/$(basename "$cmd")"
		fi
	done
fi

# Merge MCP servers into ~/.claude.json
python3 "$DOTFILES_DIR/claude/merge_mcp.py" "$DOTFILES_DIR/agents/mcp.json" "$HOME/.claude.json"
