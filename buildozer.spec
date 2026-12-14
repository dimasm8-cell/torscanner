[app]

title = Tor Scanner
package.name = torscanner
package.domain = org.torscanner

source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json,ttf

version = 1.0
requirements = python3,kivy

orientation = portrait
fullscreen = 0

android.permissions = INTERNET

# --- Настройки сборки ---
android.accept_sdk_license = True
android.sdk_path = /usr/local/lib/android/sdk
android.skip_update = True
android.build_tools_version = 35.0.0

android.api = 34
android.minapi = 21
android.ndk = 28c
android.ndk_api = 21

android.archs = arm64-v8a, armeabi-v7a

# Ветка python-for-android (master совместим с NDK 28c)
p4a.branch = master

# icon.filename = %(source.dir)s/icon.png

[buildozer]

log_level = 2
warn_on_root = 1
