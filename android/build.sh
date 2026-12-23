#!/usr/bin/env bash
# Builds the APK with the Android SDK tools alone, no Gradle. Output: android/build/streamduck.apk
set -euo pipefail
cd "$(dirname "$0")"
sdk="${ANDROID_HOME:-$HOME/Android/Sdk}"
tools="$sdk/build-tools/36.1.0"
platform="$sdk/platforms/android-35/android.jar"
# javac comes from JAVA_HOME, PATH or the JDKs an IDE downloaded to ~/.jdks.
javac="${JAVA_HOME:+$JAVA_HOME/bin/javac}"
[ -x "$javac" ] || javac="$(command -v javac || ls -d "$HOME"/.jdks/*/bin/javac 2>/dev/null | tail -1)"
[ -x "$javac" ] || { echo "javac not found; set JAVA_HOME." >&2; exit 1; }
keystore="$HOME/.android/debug.keystore"
[ -f "$keystore" ] || { echo "No signing keystore: $keystore" >&2; exit 1; }

rm -rf build
mkdir -p build/classes
"$tools/aapt2" compile --dir res -o build/res.zip
"$tools/aapt2" link -I "$platform" --manifest AndroidManifest.xml -o build/base.apk build/res.zip
"$javac" --release 11 -Xlint:-options -cp "$platform" -d build/classes src/local/streamduck/*.java
"$tools/d8" --release --min-api 29 --lib "$platform" --output build build/classes/local/streamduck/*.class
(cd build && zip -q base.apk classes.dex)
"$tools/zipalign" -f 4 build/base.apk build/streamduck.apk
"$tools/apksigner" sign --ks "$keystore" --ks-pass pass:android build/streamduck.apk
echo "Built $PWD/build/streamduck.apk"
