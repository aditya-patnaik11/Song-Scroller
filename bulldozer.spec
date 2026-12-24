[app]
title = Guitar Notes
package.name = guitarnotes
package.domain = org.example.guitarnotes
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 0.5
requirements = python3,kivy,pyjnius
orientation = portrait
fullscreen = 0
android.permissions = WAKE_LOCK
android.features = android.hardware.touchscreen
android.api = 33
android.minapi = 21
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1