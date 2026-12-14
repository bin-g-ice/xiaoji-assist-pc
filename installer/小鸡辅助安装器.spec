# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['D:/自动化设计/07-饼干人王国/小鸡辅助-PC/installer/installer_main.py'],
    pathex=[],
    binaries=[],
    datas=[('D:/自动化设计/07-饼干人王国/小鸡辅助-PC/installer/payload', 'payload'), ('D:/自动化设计/07-饼干人王国/小鸡辅助-PC/installer/app.ico', '.'), ('D:/自动化设计/07-饼干人王国/小鸡辅助-PC/installer/assets', 'assets')],
    hiddenimports=[],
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
    a.binaries,
    a.datas,
    [],
    name='小鸡辅助安装器',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=True,
    icon=['D:/自动化设计/07-饼干人王国/小鸡辅助-PC/installer/app.ico'],
)
