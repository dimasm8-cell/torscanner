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
android.api = 31
android.ndk_api = 21

# Архитектуры: arm64-v8a — современные телефоны, armeabi-v7a — старые
android.archs = arm64-v8a, armeabi-v7a

# Тёмный фон окна (необязательно)
# android.presplash_color = #FFFFFF

# Иконка (положите icon.png 512x512 в корень и раскомментируйте)
# icon.filename = %(source.dir)s/icon.png

# Скрыть статус-бар (0 = показывать)
# android.hide_status_bar = 0

[buildozer]

log_level = 2
warn_on_root = 1
