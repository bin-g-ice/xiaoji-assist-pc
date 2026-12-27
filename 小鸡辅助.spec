# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('D:/小鸡辅助/小鸡辅助-PC/res', 'res')]
binaries = [('D:/小鸡辅助/_obf_build/pyarmor_runtime_000000/pyarmor_runtime.pyd', 'pyarmor_runtime_000000')]
hiddenimports = ['cv2', 'PySide6.QtSvg', 'pyarmor_runtime_000000', 'PySide6', 'app', 'app.config', 'app.core', 'app.core.adb', 'app.core.adb_sock', 'app.core.applog', 'app.core.bspatch', 'app.core.cooldown', 'app.core.device', 'app.core.features', 'app.core.gamecfg', 'app.core.guard', 'app.core.issues', 'app.core.license', 'app.core.mumusdk', 'app.core.mumuwindow', 'app.core.nav', 'app.core.ocr', 'app.core.paths', 'app.core.progress', 'app.core.runner', 'app.core.settings', 'app.core.updater', 'app.core.vision', 'app.tasks', 'app.tasks.anniversary', 'app.tasks.arena', 'app.tasks.balloon', 'app.tasks.base', 'app.tasks.bounty', 'app.tasks.candy_arena', 'app.tasks.chaos', 'app.tasks.daily_checkin', 'app.tasks.daily_hook', 'app.tasks.digit_tpl', 'app.tasks.dog_party', 'app.tasks.farm', 'app.tasks.free_reward', 'app.tasks.friend_gift', 'app.tasks.guardian_battle', 'app.tasks.guide', 'app.tasks.lab', 'app.tasks.mine', 'app.tasks.pass_task', 'app.tasks.pavilion', 'app.tasks.plaza', 'app.tasks.production', 'app.tasks.push', 'app.tasks.rift_guardian', 'app.tasks.shop_collect', 'app.tasks.soda', 'app.tasks.star', 'app.tasks.star_tower', 'app.tasks.trade', 'app.tasks.train', 'app.tasks.wish', 'app.tasks.yanshi', 'app.ui', 'app.ui.announce_ui', 'app.ui.emulator_dialog', 'app.ui.main_window', 'app.ui.theme', 'app.ui.update_ui', 'app.version', 'atexit', 'base64', 'bz2', 'collections', 'contextlib', 'ctypes', 'ctypes.wintypes', 'cv2', 'datetime', 'faulthandler', 'fcntl', 'glob', 'hashlib', 'hmac', 'json', 'math', 'msvcrt', 'numpy', 'os', 'rapidocr_onnxruntime', 're', 'shutil', 'socket', 'ssl', 'string', 'struct', 'subprocess', 'sys', 'tempfile', 'threading', 'time', 'traceback', 'urllib.error', 'urllib.parse', 'urllib.request', 'uuid', 'winreg', 'zipfile']
tmp_ret = collect_all('rapidocr_onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['D:/小鸡辅助/_obf_build/main.py'],
    pathex=['D:/小鸡辅助/_obf_build'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='小鸡辅助',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['D:/小鸡辅助/小鸡辅助-PC/res/app.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='小鸡辅助',
)
