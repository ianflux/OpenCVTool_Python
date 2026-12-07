# -*- mode: python ; coding: utf-8 -*-
import os
import glob
import struct


def _find_runtime_dir():
    """定位海康 MVS 运行时目录（按构建位数，校验 Runtime/<bits> 子目录存在）。

    注意：环境变量 MVCAM_COMMON_RUNENV 可能被 MVS 设为非运行时目录（如
    Development），不能盲信，必须逐个候选校验。
    """
    bits = "Win64_x64" if struct.calcsize("P") * 8 == 64 else "Win32_i86"
    env = os.environ.get("MVCAM_COMMON_RUNENV", "").strip()
    candidates = []
    if env:
        candidates.append(os.path.join(env, "Runtime", bits))
    candidates += [
        os.path.join(r"C:\Program Files (x86)\Common Files\MVS", "Runtime", bits),
        os.path.join(r"C:\Program Files\Common Files\MVS", "Runtime", bits),
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return candidates[0] if candidates else ""


# ============================================================
#  海康 MVS SDK：随 exe 打包，目标机无需单独安装 MVS 即可取流
# ============================================================
MVS_RUNTIME = _find_runtime_dir()
runtime_binaries = []
if os.path.isdir(MVS_RUNTIME):
    for pattern in ("*.dll", "*.ini", "*.manifest"):
        for f in glob.glob(os.path.join(MVS_RUNTIME, pattern)):
            runtime_binaries.append((f, "."))  # 放到 _MEIPASS 根目录
    # ThirdParty 子目录（FFmpeg/MinGW 运行时）一并打包，保持相对布局
    tp = os.path.join(MVS_RUNTIME, "ThirdParty")
    if os.path.isdir(tp):
        for f in glob.glob(os.path.join(tp, "*")):
            if os.path.isfile(f):
                runtime_binaries.append((f, "ThirdParty"))

# 海康 Python 绑定（MvImport），运行时由 hik_camera 通过 sys.path 导入
mvimport_src = os.path.join(SPECPATH, "MvImport")
mvimport_datas = []
if os.path.isdir(mvimport_src):
    mvimport_datas.append((mvimport_src, "MvImport"))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=runtime_binaries,
    datas=mvimport_datas,
    hiddenimports=['pytesseract', 'MvCameraControl_class'],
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
    name='ROI_Tool',
    icon=os.path.join(SPECPATH, 'ROI_Tool.ico'),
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
