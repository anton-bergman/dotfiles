#!/bin/bash
# ==============================================================================
# install.sh - Authoritative Dotfiles Orchestrator & CLI Runner
# ==============================================================================

set -e

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DOTFILES_DIR/lib/utils.sh"
source "$DOTFILES_DIR/lib/orchestrator.sh"

# --- 1. Module Registries ---
FOUNDATION_MODULES=(
	base
	core
)

ACTIVE_MODULES=(
	git
	zsh
	tmux
	nvim
	docker
	fnox
	pi
)

INACTIVE_MODULES=(
	ghostty
	claude
	opencode
	vscode
	macos
	wallpapers
	python-lab
	sandbox
)

MODULES=("${FOUNDATION_MODULES[@]}" "${ACTIVE_MODULES[@]}" "${INACTIVE_MODULES[@]}")

META_MODULE_KEYS=(
	agents
	terminal
	editors
	desktop
)

# --- 2. Module Metadata & Dynamic Resolvers ---
get_meta_module() {
	case "$1" in
	agents) echo "pi claude opencode" ;;
	terminal) echo "zsh tmux ghostty" ;;
	editors) echo "nvim vscode" ;;
	desktop) echo "ghostty macos wallpapers" ;;
	*) echo "" ;;
	esac
}

get_mise_tools() {
	local mod="$1"
	python3 -c '
import sys, re

target_mod = sys.argv[1]
with open("'"$DOTFILES_DIR"'/mise/config.toml") as f:
    lines = f.readlines()

in_tools = False
current_mod = ""
tools = []

for line in lines:
    raw = line.strip()
    if raw.startswith("[tools]"):
        in_tools = True
        continue
    elif raw.startswith("["):
        in_tools = False
        continue

    if not in_tools:
        continue

    if raw.startswith("# Module:"):
        m = re.search(r"# Module:\s*([a-zA-Z0-9_-]+)", raw)
        if m:
            current_mod = m.group(1)
        continue

    if current_mod == target_mod and "=" in raw and not raw.startswith("#"):
        key = raw.split("=")[0].strip().strip("\"")
        tools.append(key)

print(" ".join(tools))
' "$mod"
}

get_bootstrap_packages() {
	local mod="$1"
	python3 -c '
import sys, re

target_mod = sys.argv[1]
with open("'"$DOTFILES_DIR"'/mise/config.toml") as f:
    lines = f.readlines()

in_bootstrap = False
current_mod = ""
pkgs = []

for line in lines:
    raw = line.strip()
    if raw.startswith("[bootstrap.packages]"):
        in_bootstrap = True
        continue
    elif raw.startswith("["):
        in_bootstrap = False
        continue

    if not in_bootstrap:
        continue

    if raw.startswith("# Module:"):
        m = re.search(r"# Module:\s*([a-zA-Z0-9_-]+)", raw)
        if m:
            current_mod = m.group(1)
        continue

    if current_mod == target_mod and "=" in raw and not raw.startswith("#"):
        key = raw.split("=")[0].strip().strip("\"")
        pkgs.append(key)

print(" ".join(pkgs))
' "$mod"
}

get_module_description() {
	case "$1" in
	base) echo "Foundation language runtimes & engines (node, python, uv, bun, poetry)" ;;
	core) echo "Universal CLI utilities (fzf, rg, btop, fastfetch, fnox, vd, typst)" ;;
	git) echo "Git version control, delta pager, GitHub CLI & Lazygit TUI" ;;
	zsh) echo "Shell environment, plugins & starship prompt" ;;
	tmux) echo "Terminal multiplexer, TPM plugins & safe copy daemon" ;;
	nvim) echo "Neovim editor, LSPs & configuration" ;;
	docker) echo "Docker runtime (colima), CLI, compose, buildx & Lazydocker TUI" ;;
	ghostty) echo "GPU terminal emulator & configuration" ;;
	fnox) echo "Secret injection & credential daemon" ;;
	pi) echo "Pi coding agent, local packages & MCP manifests" ;;
	claude) echo "Claude Code assistant, guidelines & MCP manifests" ;;
	opencode) echo "OpenCode assistant, themes & MCP manifests" ;;
	vscode) echo "Visual Studio Code editor & extensions sync" ;;
	macos) echo "AeroSpace window manager, JankyBorders & Karabiner" ;;
	python-lab) echo "Persistent data analytics environment (~/.virtualenvs/lab)" ;;
	wallpapers) echo "Desktop wallpaper downloader" ;;
	sandbox) echo "Isolated Docker + mitmproxy sandbox for AI coding agents" ;;
	*) echo "" ;;
	esac
}

# --- 3. Main Runner ---
main() {
	load_active_modules

	local positional_args=()
	while [[ $# -gt 0 ]]; do
		case "$1" in
		-v | --verbose)
			VERBOSE=true
			shift
			;;
		-q | --quiet)
			QUIET=true
			shift
			;;
		-h | --help)
			show_help
			;;
		list)
			list_modules
			;;
		upgrade)
			shift
			upgrade_system "${1:-}"
			;;
		-*)
			log_error "Unknown option: $1"
			echo "Run './install.sh --help' for usage."
			exit 1
			;;
		*)
			positional_args+=("$1")
			shift
			;;
		esac
	done

	local start_time
	start_time=$(date +%s)

	if [ ${#positional_args[@]} -eq 0 ]; then
		# Full Machine Run: Module-by-Module
		log_header "Dotfiles Provisioning (${#ACTIVE_MODULES[@]} active modules)"

		# 1. Foundation: base & core fail-fast
		sync_base
		sync_core

		# 2. Sequential Module Execution with Error Collection
		local failed_modules=()
		for mod in "${ACTIVE_MODULES[@]}"; do
			[ "$mod" = "base" ] || [ "$mod" = "core" ] && continue
			if ! sync_module "$mod"; then
				failed_modules+=("$mod")
			fi
		done

		local total_elapsed=$(($(date +%s) - start_time))

		if [ ${#failed_modules[@]} -eq 0 ]; then
			log_header "Finished: All active modules synchronized in ${total_elapsed}s"
		else
			echo -e "\n${RED}${BOLD}Completed with errors in ${total_elapsed}s:${NC}"
			for fm in "${failed_modules[@]}"; do
				echo -e "  - ${RED}$fm${NC}"
			done
			echo -e "Check $LOG_FILE for details."
			exit 1
		fi
	else
		# Targeted Run (Single Module or Meta-Module)
		local target="${positional_args[0]}"
		local expanded_targets
		expanded_targets=$(resolve_targets "$target")

		# Validate that all resolved targets exist in MODULES
		for mod in $expanded_targets; do
			if ! contains_element "$mod" "${MODULES[@]}"; then
				log_error "Unknown module or target: '$target'"
				echo "Run './install.sh list' to see all available modules and meta-modules." >&2
				exit 1
			fi
		done

		for mod in $expanded_targets; do
			if [ "$mod" = "base" ]; then
				sync_base
			elif [ "$mod" = "core" ]; then
				sync_core
			else
				ensure_base_ready
				sync_module "$mod"
			fi
		done

		local total_elapsed=$(($(date +%s) - start_time))
		log_header "Target '$target' synchronized in ${total_elapsed}s"
	fi
}

main "$@"
