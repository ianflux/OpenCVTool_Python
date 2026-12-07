"""临时诊断脚本：定位网口相机（运行后删除）"""
import sys
import cv2

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def log(msg):
    print(msg, flush=True)


log("=== 1. 扩大索引探测 (0-39) ===")
found = []
for i in range(40):
    opened = False
    if hasattr(cv2, "CAP_DSHOW"):
        for backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF):
            try:
                cap = cv2.VideoCapture(i, backend)
                if cap.isOpened():
                    cap.release()
                    found.append(i)
                    opened = True
                    break
                cap.release()
            except Exception:
                pass
    if not opened:
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            found.append(i)
        cap.release()
log("index found: " + repr(found))

log("")
log("=== 2. 枚举 DirectShow 设备名 (pygrabber) ===")
try:
    from pygrabber.dshow_graph import FilterGraph
    graph = FilterGraph()
    devices = graph.get_input_devices()
    for idx, name in enumerate(devices):
        log(f"{idx} -> {name}")
    log("total: " + str(len(devices)))
except Exception as e:
    log("pygrabber error: " + repr(e))

log("DONE")
