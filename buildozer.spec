[app]

# Название под иконкой в Android
title = Tor Scanner

# Идентификатор пакета (уникальный, латиницей, без пробелов)
package.name = torscanner
package.domain = org.torscanner

# Где лежат исходники
source.dir = .

# Какие файлы включить в сборку
source.include_exts = py,png,jpg,kv,atlas,json,ttf

# Версия (показывается в настройках Android)
version = 1.0

# Зависимости: Python 3 + Kivy. pyjnius тянется автоматически для clipboard.
requirements = python3,kivy

# Ориентация: portrait / landscape / all
orientation = portrait

# Не разворачивать на весь экран (оставляем системные панели)
fullscreen = 0

# Требуется интернет (для скачивания списка мостов и проб)
android.permissions = INTERNET

# Минимальная версия Android (API 21 = Android 5.0, покрывает 99% устройств)
android.minapi = 21

# Целевая версия (при необходимости можно поднять)
android.api = 38
android.ndk_api = 28

# Архитектуры: arm64-v8a — современные телефоны, armeabi-v7a — старые
android.archs = arm64-v8a, armeabi-v7a

# Тёмный фон окна (необязательно)
# android.presplash_color = #FFFFFF

# Иконка (положите icon.png 512x512 в корень и раскомментируйте)
# icon.filename = %(source.dir)s/icon.png

# Скрыть статус-бар (0 = показывать)
# android.hide_status_bar = 0
# Разрешить Buildozer автоматически принимать лицензии SDK
android.accept_sdk_license = True

# Запретить Buildozer обновлять SDK/build-tools во время сборки
# (чтобы он не лез за предрелизным 38.0.0rc1)
android.skip_update = True

# Явно зафиксируйте стабильную версию build-tools
android.build_tools_version = 35.0.0


[buildozer]

log_level = 2
warn_on_root = 1
