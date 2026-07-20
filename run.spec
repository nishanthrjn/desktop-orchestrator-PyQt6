# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs


pdfium_binaries = collect_dynamic_libs('pypdfium2_raw')
pdfium_datas = collect_data_files('pypdfium2_raw', includes=['version.json'])
pymupdf_datas, pymupdf_binaries, pymupdf_hiddenimports = collect_all('pymupdf')
nbformat_datas, _, nbformat_hiddenimports = collect_all('nbformat')

a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=pdfium_binaries + pymupdf_binaries,
    datas=pdfium_datas + pymupdf_datas + nbformat_datas,
    hiddenimports=['pypdfium2', 'pypdfium2_raw', 'fitz'] + pymupdf_hiddenimports + nbformat_hiddenimports,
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
    name='run',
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
)
