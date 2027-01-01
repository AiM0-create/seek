#!/usr/bin/env bash
# Installs Seek for you alone: no sudo, nothing outside your home folder.
#   - builds Seek, the ad blocker's list compiler, the helper of video calls and the
#     one that says what each tab holds in memory (needs Rust: cargo)
#   - puts `seek` in ~/.local/bin
#   - adds Seek and its icon to your app grid (~/.local/share/applications, icons)
# Run ./install.sh --default to also make it your default browser.
# Seek itself needs GTK 4, libadwaita and WebKitGTK 6.0; on Debian/Ubuntu:
#   sudo apt install cargo libgtk-4-dev libadwaita-1-dev libwebkitgtk-6.0-dev libsecret-1-dev
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"

echo "Building the ad blocker (Brave's adblock-rust)…"
(cd "$HERE/adblock-compiler" && cargo build --release --quiet)
(cd "$HERE/page-helper" && cargo build --release --quiet)
echo "Building Seek (a few minutes the first time)…"
(cd "$HERE/rust/calls" && cargo build --release --quiet)
(cd "$HERE/rust" && cargo build --release --quiet)

mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
ln -sf "$HERE/seek-browser" "$HOME/.local/bin/seek"

ICONS="$HOME/.local/share/icons/hicolor"
for f in scalable/apps/io.github.seek.Browser.svg symbolic/apps/io.github.seek.Browser-symbolic.svg; do
  install -Dm644 "$HERE/data/icons/hicolor/$f" "$ICONS/$f"
done
touch "$ICONS"  # so the desktop looks at the folder again
gtk-update-icon-cache -q -t "$ICONS" 2>/dev/null || true

cat > "$HOME/.local/share/applications/seek.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Seek
GenericName=Web Browser
Comment=A small, quiet web browser
Exec=$HERE/seek-browser %U
Icon=io.github.seek.Browser
Terminal=false
Categories=Network;WebBrowser;
MimeType=text/html;application/xhtml+xml;x-scheme-handler/http;x-scheme-handler/https;
StartupNotify=true
StartupWMClass=io.github.seek.Browser
DESKTOP
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

if [ "$1" = "--default" ]; then
  xdg-settings set default-web-browser seek.desktop
  echo "Seek is now your default browser."
fi
if ! gst-inspect-1.0 webvttenc >/dev/null 2>&1; then
  echo "For videos on the graphics chip (far less work for the processor) and some subtitles: sudo apt install gstreamer1.0-plugins-bad"
fi
echo "Installed. Open Seek from your apps, or run: seek"
