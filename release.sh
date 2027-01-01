#!/usr/bin/env bash
# Publishes a version of Seek that the others update to by themselves.
#
#   ./release.sh key     once: makes the key releases are signed with, and its public half
#   ./release.sh try     builds, packs and signs, and publishes nothing
#   ./release.sh         the same, then publishes it on GitHub
#
# The key stays on this computer, in ~/.config/seek-release/key.pem, under a passphrase
# only you know. Keep a copy of that file somewhere safe: without it, no Seek out there
# takes another update. The version is the one in rust/app/Cargo.toml.
set -e
cd "$(dirname "$(readlink -f "$0")")"
SECRET="${SEEK_RELEASE_KEY:-$HOME/.config/seek-release/key.pem}"
PUBLIC=data/update-key.txt

no() { echo "$1" >&2; exit 1; }

if [ "$1" = key ]; then
  [ -e "$SECRET" ] && no "There is a key already: $SECRET"
  mkdir -p "$(dirname "$SECRET")"
  umask 077
  echo "Choose a passphrase for the key (it is asked for at each release)."
  openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -aes256 -out "$SECRET.new"
  echo "Once more, to write its public half:"
  POINT="$(openssl pkey -in "$SECRET.new" -pubout -outform DER | tail -c 65 | od -An -v -tx1 | tr -d ' \n')"
  [ "${#POINT}" = 130 ] || no "The public half couldn't be made"
  mv "$SECRET.new" "$SECRET"
  umask 022
  echo "$POINT" > "$PUBLIC"
  echo "Made $SECRET. Commit $PUBLIC, and keep a copy of the key somewhere safe."
  exit
fi
[ -z "$1" ] || [ "$1" = try ] || no "./release.sh, ./release.sh try or ./release.sh key"

[ -s "$PUBLIC" ] && [ -s "$SECRET" ] || no "No key yet: ./release.sh key"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' rust/app/Cargo.toml | head -1)"
ARCH="$(uname -m)"
NAME="seek-$VERSION-$ARCH.tar.gz"
NOTES="$(awk -v v="## $VERSION" '$0 == v || index($0, v " ") == 1 {on = 1; next} /^## / {on = 0} on' CHANGELOG.md)"
if [ "$1" != try ]; then
  [ -z "$(git status --porcelain)" ] || no "There are changes that aren't committed"
  [ "$(git branch --show-current)" = main ] || no "Releases are made from main"
  git fetch -q origin main
  [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || no "Push main first"
  [ -n "$NOTES" ] || no "CHANGELOG.md says nothing under \"## $VERSION\""
  ! gh release view "v$VERSION" >/dev/null 2>&1 || no "$VERSION is published already: raise the version in rust/app/Cargo.toml"
fi

echo "Building Seek $VERSION…"
BUILT="$PWD/dist/build"  # apart from what runs here
export RUSTFLAGS="--remap-path-prefix=$PWD=seek --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=cargo --remap-path-prefix=$HOME=home"
for part in adblock-compiler page-helper rust/calls rust; do (cd "$part" && cargo build --release --quiet --target-dir "$BUILT/$part"); done

OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
mkdir "$OUT/in"
install -s -m755 "$BUILT/rust/release/seek" "$OUT/in/seek"
# The others, where Seek looks for them beside itself.
install -D -s -m755 "$BUILT/adblock-compiler/release/seek-adblock" "$OUT/in/adblock-compiler/target/release/seek-adblock"
install -D -s -m755 "$BUILT/page-helper/release/libseek_page.so" "$OUT/in/page-helper/target/release/libseek_page.so"
install -D -s -m755 "$BUILT/rust/calls/release/seek-calls" "$OUT/in/calls/target/release/seek-calls"
install -m644 LICENSE THIRD_PARTY.md "$OUT/in"
# Nobody's name or folders in what is published.
! grep -rlaF "$HOME" "$OUT/in" || no "A path in your home folder is in the files above"
[ "$("$OUT/in/seek" --version)" = "Seek $VERSION" ] || no "The Seek that was built isn't $VERSION"
tar -C "$OUT/in" --owner=0 --group=0 --numeric-owner --sort=name -czf "$OUT/$NAME" .

cat > "$OUT/seek-update.json" <<JSON
{"version": "$VERSION", "packages": {"$ARCH": {"name": "$NAME", "size": $(stat -c %s "$OUT/$NAME"), "sha256": "$(sha256sum "$OUT/$NAME" | cut -d' ' -f1)"}}}
JSON
echo "Signing it…"
openssl dgst -sha256 -sign "$SECRET" -out "$OUT/seek-update.json.sig" "$OUT/seek-update.json"
# As every Seek will check it, with the public half that is in this one.
{ printf '3059301306072a8648ce3d020106082a8648ce3d030107034200'; tr -d ' \n' < "$PUBLIC"; } | sed 's/../\\x&/g' | xargs -0 printf '%b' > "$OUT/public.der"
openssl dgst -sha256 -verify "$OUT/public.der" -keyform DER -signature "$OUT/seek-update.json.sig" "$OUT/seek-update.json" \
  || no "The key doesn't fit $PUBLIC"

if [ "$1" = try ]; then
  mkdir -p dist && cp "$OUT/$NAME" "$OUT"/seek-update.json* dist/
  echo "Made, and not published: $(ls dist | tr '\n' ' ')in dist/"
  exit
fi
gh release create "v$VERSION" "$OUT/$NAME" "$OUT/seek-update.json" "$OUT/seek-update.json.sig" \
  --target "$(git rev-parse HEAD)" --title "Seek $VERSION" --notes "$NOTES"
echo "Published. The others get it within a day."
