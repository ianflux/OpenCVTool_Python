# -*- coding: utf-8 -*-
"""验证脚本：检查 hik_camera 模块导入与设备枚举、打开抓帧"""
import sys
import os

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 运行方式：python tools/_diag_hik.py —— 需把项目根目录加入路径以导入 hik_camera
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hik_camera


def log(m):
    print(m, flush=True)


log(f"python: {sys.version}")
log(f"64bit: {sys.maxsize > 2**32}")
log(f"hik_sdk_available: {hik_camera.hik_sdk_available()}")
log(f"hik_sdk_error: {hik_camera.hik_sdk_error()}")

if hik_camera.hik_sdk_available():
    devices = hik_camera.list_devices()
    log(f"devices count: {len(devices)}")
    for d in devices:
        log(f"  [{d['index']}] {d['desc']}  model={d['model']} serial={d['serial']} ip={d['ip']}")
else:
    log("SDK 不可用，无法枚举")

# ---- 打开相机抓帧测试 ----
log("")
log("=== 打开相机抓帧 ===")
cam = hik_camera.HikCamera(0)
ok = cam.open()
log(f"open: {ok}, isOpened: {cam.isOpened()}, desc: {cam.source_desc}")
if ok:
    log(f"fps(get): {cam.get(cam.CAP_PROP_FPS)}")
    # 应用分辨率 1280x960（MV-CU120 默认）
    log(f"set Width: {cam.set(cam.CAP_PROP_FRAME_WIDTH, 1280)}")
    log(f"set Height: {cam.set(cam.CAP_PROP_FRAME_HEIGHT, 960)}")
    for i in range(6):
        r, frame = cam.read()
        if r and frame is not None:
            mean = float(frame.mean())
            log(f"read[{i}] ok shape={frame.shape} mean={mean:.1f} dtype={frame.dtype}")
        else:
            log(f"read[{i}] FAILED (r={r})")
    cam.release()
    log(f"released, isOpened: {cam.isOpened()}")

hik_camera.hik_finalize()
log("DONE")
