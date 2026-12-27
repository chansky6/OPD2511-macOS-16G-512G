#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="${1:-$SCRIPT_DIR/out}"
APP="$OUT_DIR/IcelandCamera.app"
EXT="$APP/Contents/Library/SystemExtensions/com.opd2511.icelandcamera.ext.systemextension"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$EXT/Contents/MacOS"

# 1. Host Info.plist & entitlements
cat > "$APP/Contents/Info.plist" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>IcelandCamera</string>
  <key>CFBundleIdentifier</key><string>com.opd2511.icelandcamera</string>
  <key>CFBundleName</key><string>IcelandCamera</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.1</string>
  <key>CFBundleVersion</key><string>3</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSSystemExtensionUsageDescription</key><string>Enables OPPO Pad 5 Pro native front camera in macOS apps.</string>
</dict>
</plist>
EOF

cat > "$OUT_DIR/host.entitlements" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>com.apple.developer.system-extension.install</key><true/>
  <key>com.apple.security.application-groups</key>
  <array>
    <string>com.opd2511.icelandcamera</string>
  </array>
</dict>
</plist>
EOF

# 2. Extension Info.plist & entitlements
cat > "$EXT/Contents/Info.plist" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>com.opd2511.icelandcamera.ext</string>
  <key>CFBundleIdentifier</key><string>com.opd2511.icelandcamera.ext</string>
  <key>CFBundleName</key><string>IcelandCameraExtension</string>
  <key>CFBundlePackageType</key><string>SYSX</string>
  <key>CFBundleShortVersionString</key><string>1.1</string>
  <key>CFBundleVersion</key><string>3</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSSystemExtensionUsageDescription</key><string>OPPO Pad 5 Pro native front camera driver.</string>
  <key>CMIOExtension</key>
  <dict>
    <key>CMIOExtensionMachServiceName</key><string>com.opd2511.icelandcamera.ext</string>
  </dict>
</dict>
</plist>
EOF

cat > "$OUT_DIR/ext.entitlements" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>com.apple.security.app-sandbox</key><true/>
  <key>com.apple.security.application-groups</key>
  <array>
    <string>com.opd2511.icelandcamera</string>
    <string>com.opd2511.icelandcamera.ext</string>
  </array>
  <key>com.apple.security.exception.iokit-user-client-class</key>
  <array>
    <string>IcelandCameraUserClient</string>
  </array>
  <key>com.apple.security.temporary-exception.iokit-user-client-class</key>
  <array>
    <string>IcelandCameraUserClient</string>
  </array>
</dict>
</plist>
EOF

# 3. Compile arm64 binaries
clang -arch arm64 -O2 -fobjc-arc "$SCRIPT_DIR/host.m" \
  -framework Cocoa -framework SystemExtensions \
  -o "$APP/Contents/MacOS/IcelandCamera"

clang -arch arm64 -O2 -fobjc-arc "$SCRIPT_DIR/ext.m" \
  -framework Foundation -framework CoreMediaIO -framework CoreMedia -framework CoreVideo -framework IOKit \
  -o "$EXT/Contents/MacOS/com.opd2511.icelandcamera.ext"

# 4. Ad-hoc sign extension then host app
codesign --force --sign - --entitlements "$OUT_DIR/ext.entitlements" "$EXT"
codesign --force --sign - --entitlements "$OUT_DIR/host.entitlements" "$APP"

codesign -dv --verbose=2 "$EXT"
codesign -dv --verbose=2 "$APP"
echo "BUILT_OK: $APP"
