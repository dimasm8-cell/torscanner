[app]

title = Tor Scanner
package.name = torscanner
package.domain = org.torscanner

source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json,ttf

version = 1.0
requirements = python3,kivy==2.3.0

orientation = portrait
fullscreen = 0

android.permissions = INTERNET

# --- Стабильная связка p4a + NDK 25b + API 33 (Python 3.11) ---
android.accept_sdk_license = True
android.sdk_path = /usr/local/lib/android/sdk
android.skip_update = False
android.build_tools_version = 33.0.2

android.api = 33
android.minapi = 21
android.ndk = 25b
android.ndk_api = 21

# Одна архитектура — чтобы не упасть по памяти/таймауту
android.archs = arm64-v8a

p4a.branch = v2024.01.21

# icon.filename = %(source.dir)s/icon.png

[buildozer]

log_level = 2
warn_on_root = 1
