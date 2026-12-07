"""临时快速诊断：枚举 DirectShow 设备名 + 按名打开测试（运行后删除）"""
import sys
import cv2

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
try:
    cv2.setLogLevel(cv2.LOG_LEVEL_ERROR)
except Exception:
    pass


def log(m):
    print(m, flush=True)


log("=== pygrabber 设备枚举 ===")
devices = []
try:
    from pygrabber.dshow_graph import FilterGraph
    graph = FilterGraph()
    devices = graph.get_input_devices()
    for i, n in enumerate(devices):
        log(f"{i} -> {n}")
    log("total: " + str(len(devices)))
except Exception as e:
    log("pygrabber error: " + repr(e))

log("")
log("=== opencv 按设备名打开测试 ===")
for i, name in enumerate(devices):
    try:
        cap = cv2.VideoCapture(f"@device:dshow:{name}", cv2.CAP_DSHOW)
        ok = cap.isOpened()
        log(f"[{i}] {name}: opened={ok}")
        if ok:
            ret, frame = cap.read()
            if frame is not None:
                log(f"   read={ret} shape={frame.shape[:2]}")
            else:
                log(f"   read={ret} frame=None")
            cap.release()
    except Exception as e:
        log(f"[{i}] {name}: EXC {repr(e)}")
log("DONE")
