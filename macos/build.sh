#!/bin/sh
# Build dist/AnyShape.app, the native window around a project's daemon. Needs swiftc (the Xcode
# command line tools) and nothing else. Usage: macos/build.sh [DIST_DIR]
# The app starts daemons with this checkout's code and the main checkout's .venv Python; set
# ANYSHAPE_PYTHON to use another interpreter. `tools/bundle` sets ANYSHAPE_COMMIT: the window of an app
# that carries its own interpreter and code, unsigned until it is whole.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
top=$(cd "$here/.." && pwd)
main=$(git -C "$top" worktree list --porcelain 2>/dev/null | awk '/^worktree /{print substr($0, 10); exit}')
py=${ANYSHAPE_PYTHON:-${main:-$top}/.venv/bin/python}
dist=${1:-$top/dist}
final=$dist/AnyShape.app
# A running app keeps its files: one is built beside it and takes its place only while nothing runs from
# it. The app replaced stays in that folder.
free() {
  [ -z "$(/usr/sbin/lsof -t -- "$final"/Contents/MacOS/* "$final"/Contents/Resources/python/bin/* 2>/dev/null)" ] ||
    { echo "$final is running: quit it, then build again" >&2; exit 3; }
}
free
mkdir -p "$dist/.build"
stage=$(mktemp -d "$dist/.build/XXXXXX")
app=$stage/AnyShape.app
commit=${ANYSHAPE_COMMIT:-}
exe=AnyShape
[ -z "$commit" ] || exe=AnyShapeWindow  # `anyshape` sits beside it, on disks that ignore case
bin=$app/Contents/MacOS/$exe
min=13.3  # WKWebView.isInspectable

mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
[ -f "$dist/.gitignore" ] || printf '*\n' > "$dist/.gitignore"   # dist/ is never committed
swiftc -O -swift-version 5 -suppress-warnings -target "$(uname -m)-apple-macos$min" -o "$bin" "$here/AnyShape.swift" \
  -framework AppKit -framework WebKit

icons=$(mktemp -d)/AnyShape.iconset
"$bin" --iconset "$icons"
iconutil -c icns -o "$app/Contents/Resources/AnyShape.icns" "$icons"

# ponytail: this build finds the code and Python at the paths baked in below, so moving the repository
# or its .venv needs a rebuild (ANYSHAPE_ROOT and ANYSHAPE_PYTHON override them at run time).
# Upgrade: `tools/bundle`, the app that carries both.
version=$(sed -n 's/^__version__ = "\([0-9.]*\)".*/\1/p' "$top/anyshape/__init__.py")
[ -n "$version" ] || { echo "no version in anyshape/__init__.py" >&2; exit 1; }
[ -n "$commit" ] || version=$version-dev
build=$(git -C "$top" rev-list --count "${commit:-HEAD}" 2>/dev/null || echo 0)
# The standard About panel shows this file under the version and the build number.
made=$(git -C "$top" rev-parse --short=7 "${commit:-HEAD}" 2>/dev/null || true)
[ -z "$made" ] || printf '<p align="center" style="font: 11px -apple-system; color: gray">Commit %s</p>\n' "$made" \
  > "$app/Contents/Resources/Credits.html"
xml() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g'; }
if [ -n "$commit" ]; then
  id=io.github.nikhi1g.anyshape  # the released app: its own identity, never taken for a checkout's build
  code="<key>AnyShapeCommit</key><string>$commit</string>"
else
  id=local.anyshape.app
  code="<key>AnyShapeRoot</key><string>$(xml "$top")</string>
  <key>AnyShapePython</key><string>$(xml "$py")</string>"
fi
cat > "$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Any Shape</string>
  <key>CFBundleDisplayName</key><string>Any Shape</string>
  <key>CFBundleIdentifier</key><string>$id</string>
  <key>CFBundleExecutable</key><string>$exe</string>
  <key>CFBundleIconFile</key><string>AnyShape</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>CFBundleVersion</key><string>$build</string>
  <key>LSMinimumSystemVersion</key><string>$min</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSSupportsAutomaticTermination</key><false/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>CFBundleDocumentTypes</key>
  <array>
    <dict>
      <key>CFBundleTypeName</key><string>Any Shape Project</string>
      <key>CFBundleTypeRole</key><string>Editor</string>
      <key>LSHandlerRank</key><string>Alternate</string>
      <key>LSItemContentTypes</key><array><string>public.folder</string><string>public.json</string></array>
    </dict>
  </array>
  $code
</dict>
</plist>
EOF
[ -n "$commit" ] || codesign --force --sign - "$app" >/dev/null 2>&1 || true
free
[ ! -e "$final" ] || mv "$final" "$stage/previous"
mv "$app" "$final"
echo "built $final"
