#!/bin/bash
set -e
DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$DOTFILES_DIR/lib/utils.sh"

WALLPAPERS_DIR="$DOTFILES_DIR/wallpapers"
mkdir -p "$WALLPAPERS_DIR"

declare -a WALLPAPERS=(
	"wallhaven-d8386j.png|https://w.wallhaven.cc/full/d8/wallhaven-d8386j.png|Sylvain Sarrailh - Space Rocket (5156x2160)"
)

download_wallpaper() {
	local filename="$1"
	local url="$2"
	local target_path="$WALLPAPERS_DIR/$filename"

	if [ -f "$target_path" ]; then
		return 0
	fi

	if curl -fsSL -o "$target_path" "$url" 2>/dev/null; then
		if file "$target_path" | grep -qE 'image|PNG|JPEG'; then
			return 0
		else
			rm -f "$target_path"
			return 1
		fi
	fi
	return 1
}

for entry in "${WALLPAPERS[@]}"; do
	IFS='|' read -r filename url description <<<"$entry"
	download_wallpaper "$filename" "$url" || true
done
