#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="${1:-$SCRIPT_DIR/out}"
rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR"

# 1. PadMonitor.app (60/90/120/144Hz DFPS, 4-mode perf/thermal, battery/temp/CPU/GPU monitor)
MON="$OUT_DIR/PadMonitor.app"
mkdir -p "$MON/Contents/MacOS"
cp "$SCRIPT_DIR/PadMonitor/Info.plist" "$MON/Contents/Info.plist"
clang -arch arm64 -O2 -fobjc-arc "$SCRIPT_DIR/PadMonitor/main.m" \
  -framework Cocoa -framework CoreAudio -framework QuartzCore -framework IOKit \
  -o "$MON/Contents/MacOS/PadMonitor"
codesign --force --sign - "$MON"

# 2. PadFpsHud.app (real-time FPS overlay)
HUD="$OUT_DIR/PadFpsHud.app"
mkdir -p "$HUD/Contents/MacOS"
cp "$SCRIPT_DIR/PadFpsHud/Info.plist" "$HUD/Contents/Info.plist"
clang -arch arm64 -O2 -fobjc-arc "$SCRIPT_DIR/PadFpsHud/main.m" \
  -framework Cocoa -framework QuartzCore -framework IOKit \
  -o "$HUD/Contents/MacOS/PadFpsHud"
codesign --force --sign - "$HUD"

# 3. PadAudio.app (6-speaker EQ control panel)
AUD="$OUT_DIR/PadAudio.app"
mkdir -p "$AUD/Contents/MacOS"
cat > "$AUD/Contents/Info.plist" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
  <key>CFBundleName</key><string>PadAudio</string>
  <key>CFBundleDisplayName</key><string>平板音效 EQ</string>
  <key>CFBundleIdentifier</key><string>com.unixnu.padaudio</string>
  <key>CFBundleExecutable</key><string>PadAudio</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>15.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
clang -arch arm64 -O2 -fobjc-arc -I"$SCRIPT_DIR/PadAudio" "$SCRIPT_DIR/PadAudio/main.m" \
  -framework Cocoa -framework CoreAudio \
  -o "$AUD/Contents/MacOS/PadAudio"
codesign --force --sign - "$AUD"

# 4. ShengAudioPlugIn_eq (optional HAL plugin binary for EQ)
clang -arch arm64 -O2 -bundle -I"$SCRIPT_DIR/PadAudio" "$SCRIPT_DIR/PadAudio/ShengAudioPlugIn_eq.c" \
  -framework CoreFoundation -framework CoreAudio -framework IOKit \
  -o "$OUT_DIR/ShengAudioPlugIn_eq"
codesign --force --sign - "$OUT_DIR/ShengAudioPlugIn_eq"

echo "BUILT_OK: PadMonitor.app, PadFpsHud.app, PadAudio.app, ShengAudioPlugIn_eq"
