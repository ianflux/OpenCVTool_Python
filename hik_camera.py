# -*- coding: utf-8 -*-
"""海康威视 MVS（机器视觉）SDK 相机封装

优先使用海康 SDK（MvCameraControl）抓取工业相机（GigE / USB3 Vision），
对外提供与 cv2.VideoCapture 相近的最小接口，便于 main.py 无缝切换：

    HikCamera.isOpened() -> bool
    HikCamera.set(prop, value) -> bool     # 仅支持分辨率（CAP_PROP_FRAME_WIDTH/HEIGHT）
    HikCamera.get(prop) -> float           # 仅支持帧率（CAP_PROP_FPS）
    HikCamera.read() -> (ok, frame_bgr)    # 返回 numpy BGR 图像
    HikCamera.release()
    HikCamera.source_desc                   # 设备描述（型号/序列号）

依赖与降级：
- 依赖项目内 MvImport/ 目录（由 MVS SDK 的 Development/Samples/Python 拷入）。
- 自动根据 Python 位数加载对应 Runtime DLL（Win32_i86 / Win64_x64）。
- 若 SDK 不可用（未安装 / 缺 DLL / 位数不匹配 / 无法导入），模块安全降级：
  hik_sdk_available() 返回 False，list_devices() 返回 []，
  由调用方回退到 OpenCV / DirectShow 路径。
"""

import os
import sys
import ctypes
from ctypes import *

import numpy as np

# ---------------- DLL 搜索路径 ----------------
_IS_64BIT = sys.maxsize > 2**32


def _runtime_dir():
    """返回海康运行时 DLL 目录（兼容 PyInstaller 打包布局）。

    优先 PyInstaller 打包解压目录（_MEIPASS），否则在候选安装位置中查找，
    并校验 Runtime/<位数> 子目录确实存在。注意：环境变量 MVCAM_COMMON_RUNENV
    可能被 MVS 设为非运行时目录（如 Development），故不能盲信，必须校验。
    """
    # PyInstaller 打包：DLL 随 exe 解压到 _MEIPASS 根目录
    base = getattr(sys, "_MEIPASS", None)
    if base and os.path.isfile(os.path.join(base, "MvCameraControl.dll")):
        return base
    bits = "Win64_x64" if _IS_64BIT else "Win32_i86"
    env = os.environ.get("MVCAM_COMMON_RUNENV", "").strip()
    candidates = []
    if env:
        candidates.append(os.path.join(env, "Runtime", bits))
    candidates += [
        os.path.join(r"C:\Program Files (x86)\Common Files\MVS", "Runtime", bits),
        os.path.join(r"C:\Program Files\Common Files\MVS", "Runtime", bits),
    ]
    for c in candidates:
        if os.path.isfile(os.path.join(c, "MvCameraControl.dll")):
            return c
    return candidates[0] if candidates else ""


_RUNTIME_DIR = _runtime_dir()
if os.path.isdir(_RUNTIME_DIR):
    # 让 MvCameraControl.dll 及其依赖（HCCore.dll 等）可被解析加载
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(_RUNTIME_DIR)
    os.environ["PATH"] = _RUNTIME_DIR + os.pathsep + os.environ.get("PATH", "")

# ---------------- 导入 MvImport ----------------
_HERE = os.path.dirname(os.path.abspath(__file__))
_MVIMPORT = os.path.join(_HERE, "MvImport")
if not os.path.isdir(_MVIMPORT):
    # PyInstaller 打包：绑定文件位于 _MEIPASS/MvImport
    base = getattr(sys, "_MEIPASS", None)
    if base:
        _MVIMPORT = os.path.join(base, "MvImport")
if os.path.isdir(_MVIMPORT):
    sys.path.insert(0, _MVIMPORT)

_SDK = False
_SDK_IMPORT_ERROR = None
if _MVIMPORT and os.path.isdir(_MVIMPORT):
    try:
        from MvCameraControl_class import (  # type: ignore
            MvCamera,
            MV_CC_DEVICE_INFO_LIST,
            MV_CC_DEVICE_INFO,
            MV_FRAME_OUT,
            MV_CC_PIXEL_CONVERT_PARAM,
            MVCC_FLOATVALUE,
            MV_GIGE_DEVICE,
            MV_USB_DEVICE,
            MV_ACCESS_Exclusive,
            MV_TRIGGER_MODE_OFF,
        )
        from PixelType_header import PixelType_Gvsp_BGR8_Packed  # type: ignore
        _SDK = True
    except Exception as _exc:  # noqa: BLE001 - 导入失败即降级
        _SDK = False
        _SDK_IMPORT_ERROR = _exc


def hik_sdk_available():
    """海康 SDK 是否可用（可导入 + DLL 可加载）"""
    return bool(_SDK)


def hik_sdk_error():
    """SDK 不可用时返回原因字符串，可用时返回 None"""
    if _SDK:
        return None
    if _SDK_IMPORT_ERROR is None:
        return "未找到 MvImport 绑定文件（项目内需包含 MvImport/ 目录）"
    return f"海康 SDK 导入失败：{_SDK_IMPORT_ERROR}"


# ---------------- SDK 生命周期（引用计数） ----------------
_sdk_init_count = 0


def _ensure_initialized():
    """初始化 SDK（引用计数，可多次调用）"""
    global _sdk_init_count
    if not _SDK:
        return False
    if _sdk_init_count == 0:
        MvCamera.MV_CC_Initialize()
    _sdk_init_count += 1
    return True


def _release_initialized():
    """释放一次初始化；计数归零时反初始化 SDK"""
    global _sdk_init_count
    if _sdk_init_count > 0:
        _sdk_init_count -= 1
        if _sdk_init_count == 0:
            try:
                MvCamera.MV_CC_Finalize()
            except Exception:
                pass


def hik_finalize():
    """应用退出时强制反初始化 SDK（若仍有引用）"""
    global _sdk_init_count
    if not _SDK:
        return
    while _sdk_init_count > 0:
        _release_initialized()


# ---------------- 工具函数 ----------------
def _decode(arr):
    """安全地把 ctypes 字符数组解码为字符串（在首个 \\0 处截断）"""
    data = memoryview(arr).tobytes()
    idx = data.find(b"\x00")
    if idx != -1:
        data = data[:idx]
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _gige_ip(info):
    ip = int(info.SpecialInfo.stGigEInfo.nCurrentIp)
    return ".".join(str((ip >> (8 * k)) & 0xFF) for k in range(3, -1, -1))


def _describe(info):
    """根据设备信息生成描述字符串"""
    try:
        if int(info.nTLayerType) == MV_GIGE_DEVICE:
            model = _decode(info.SpecialInfo.stGigEInfo.chModelName)
            serial = _decode(info.SpecialInfo.stGigEInfo.chSerialNumber)
            ip = _gige_ip(info)
            return f"GigE {model} (SN:{serial} IP:{ip})"
        if int(info.nTLayerType) == MV_USB_DEVICE:
            model = _decode(info.SpecialInfo.stUsb3VInfo.chModelName)
            serial = _decode(info.SpecialInfo.stUsb3VInfo.chSerialNumber)
            return f"USB3 {model} (SN:{serial})"
    except Exception:
        pass
    return f"Device[{info.nTLayerType}]"


def list_devices():
    """枚举海康 SDK 可发现的设备。

    Returns:
        list[dict]，每个元素含 index/model/serial/ip/kind/tlayer/desc；
        SDK 不可用或无设备时返回 []。
    """
    if not _SDK:
        return []
    if not _ensure_initialized():
        return []
    devices = []
    try:
        dev_list = MV_CC_DEVICE_INFO_LIST()
        ret = MvCamera.MV_CC_EnumDevices(MV_GIGE_DEVICE | MV_USB_DEVICE, dev_list)
        if ret != 0:
            return []
        for i in range(dev_list.nDeviceNum):
            info = cast(
                dev_list.pDeviceInfo[i], POINTER(MV_CC_DEVICE_INFO)
            ).contents
            tlayer = int(info.nTLayerType)
            if tlayer == MV_GIGE_DEVICE:
                model = _decode(info.SpecialInfo.stGigEInfo.chModelName)
                serial = _decode(info.SpecialInfo.stGigEInfo.chSerialNumber)
                ip = _gige_ip(info)
                d = {
                    "index": i, "model": model, "serial": serial, "ip": ip,
                    "kind": "GigE", "tlayer": tlayer,
                    "desc": f"GigE {model} (SN:{serial} IP:{ip})",
                }
            elif tlayer == MV_USB_DEVICE:
                model = _decode(info.SpecialInfo.stUsb3VInfo.chModelName)
                serial = _decode(info.SpecialInfo.stUsb3VInfo.chSerialNumber)
                d = {
                    "index": i, "model": model, "serial": serial, "ip": "",
                    "kind": "USB3", "tlayer": tlayer,
                    "desc": f"USB3 {model} (SN:{serial})",
                }
            else:
                continue
            devices.append(d)
    except Exception:
        return []
    finally:
        _release_initialized()
    return devices


# ---------------- 相机封装 ----------------
class HikCamera:
    """海康 SDK 相机封装（接口兼容 cv2.VideoCapture 常用子集）"""

    # cv2.VideoCapture 属性常量（避免在封装层强依赖 cv2）
    CAP_PROP_FRAME_WIDTH = 3
    CAP_PROP_FRAME_HEIGHT = 4
    CAP_PROP_FPS = 5

    DEFAULT_TIMEOUT_MS = 500  # 单次取帧超时，避免无帧时长时间卡 UI

    def __init__(self, dev_index=0):
        self._dev_index = int(dev_index)
        self._cam = MvCamera() if _SDK else None
        self._dev_info = None
        self._opened = False
        self._grabbing = False
        self._released = False
        self._init_held = False
        self._size = None          # 最近一帧尺寸 (w, h)
        self._fps = 30.0           # 帧率（尽力从相机读取）
        self._source_desc = f"HikDevice[{self._dev_index}]"
        self._cvt_buf = None       # 像素转换输出缓存（按尺寸复用）
        self._cvt_buf_size = 0
        self._st_frame = None      # 复用的取帧结构体（避免每帧分配）

    # ---------- 属性 ----------
    @property
    def source_desc(self):
        return self._source_desc

    @property
    def frame_size(self):
        return self._size

    # ---------- 打开 / 关闭 ----------
    def open(self):
        """打开指定索引的设备（含 GigE 最优包长、触发模式关）"""
        if not _SDK or self._opened:
            return self._opened
        if not _ensure_initialized():
            return False
        self._init_held = True
        try:
            dev_list = MV_CC_DEVICE_INFO_LIST()
            ret = MvCamera.MV_CC_EnumDevices(
                MV_GIGE_DEVICE | MV_USB_DEVICE, dev_list
            )
            if ret != 0 or self._dev_index >= dev_list.nDeviceNum:
                return False
            info = cast(
                dev_list.pDeviceInfo[self._dev_index],
                POINTER(MV_CC_DEVICE_INFO),
            ).contents
            if self._cam.MV_CC_CreateHandle(info) != 0:
                return False
            self._dev_info = info
            if self._cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0) != 0:
                self._destroy_handle()
                return False
            self._opened = True
            self._source_desc = _describe(info)

            # GigE：设置最优网络包大小（防丢包）
            if int(info.nTLayerType) == MV_GIGE_DEVICE:
                try:
                    pkt = self._cam.MV_CC_GetOptimalPacketSize()
                    if int(pkt) > 0:
                        self._cam.MV_CC_SetIntValue("GevSCPSPacketSize", int(pkt))
                except Exception:
                    pass
            # 触发模式关（自由运行），避免抓不到帧
            try:
                self._cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
            except Exception:
                pass
            # 读取当前帧率（尽力而为）
            self._fps = self._read_fps()
            return True
        except Exception:
            self._close_internal()
            return False

    def _destroy_handle(self):
        try:
            self._cam.MV_CC_DestroyHandle()
        except Exception:
            pass

    def _close_internal(self):
        """打开失败/关闭时统一释放（不重复释放 init）"""
        if self._released:
            return
        if self._opened:
            try:
                if self._grabbing:
                    self._cam.MV_CC_StopGrabbing()
                    self._grabbing = False
                self._cam.MV_CC_CloseDevice()
            except Exception:
                pass
            self._destroy_handle()
            self._opened = False
        if self._init_held:
            self._init_held = False
            _release_initialized()
        self._released = True

    def release(self):
        """停止取流、关闭设备、销毁句柄并释放 SDK 初始化"""
        self._close_internal()

    def isOpened(self):
        return self._opened

    # ---------- 参数设置 / 读取 ----------
    def set(self, prop, value):
        """仅支持分辨率：CAP_PROP_FRAME_WIDTH(3) / CAP_PROP_FRAME_HEIGHT(4)"""
        if not self._opened:
            return False
        try:
            if prop == self.CAP_PROP_FRAME_WIDTH:
                return self._cam.MV_CC_SetIntValue("Width", int(value)) == 0
            if prop == self.CAP_PROP_FRAME_HEIGHT:
                return self._cam.MV_CC_SetIntValue("Height", int(value)) == 0
        except Exception:
            pass
        return False

    def get(self, prop):
        """仅支持帧率：CAP_PROP_FPS(5)"""
        if prop == self.CAP_PROP_FPS:
            return self._fps
        return 0.0

    def _read_fps(self):
        try:
            st = MVCC_FLOATVALUE()
            if self._cam.MV_CC_GetFloatValue("AcquisitionFrameRate", st) == 0:
                if st.fCurValue > 0:
                    return float(st.fCurValue)
        except Exception:
            pass
        return 30.0

    # ---------- 取流 ----------
    def _ensure_grabbing(self):
        if self._grabbing:
            return True
        try:
            if self._cam.MV_CC_StartGrabbing() == 0:
                self._grabbing = True
        except Exception:
            self._grabbing = False
        return self._grabbing

    def read(self):
        """读取一帧（首次调用时自动 StartGrabbing）。

        Returns:
            (ok, frame)：frame 为 numpy BGR 图像；失败返回 (False, None)。
        """
        if self._released or not self._opened:
            return False, None
        if not self._ensure_grabbing():
            return False, None

        # 复用实例级结构体，避免每帧分配
        if self._st_frame is None:
            self._st_frame = MV_FRAME_OUT()
        st_frame = self._st_frame
        memset(byref(st_frame), 0, sizeof(st_frame))
        try:
            ret = self._cam.MV_CC_GetImageBuffer(st_frame, self.DEFAULT_TIMEOUT_MS)
            if ret != 0 or not st_frame.pBufAddr:
                return False, None
            info = st_frame.stFrameInfo
            w = int(info.nExtendWidth) or int(info.nWidth)
            h = int(info.nExtendHeight) or int(info.nHeight)
            frame_len = int(info.nFrameLenEx) or int(info.nFrameLen)
            src_type = int(info.enPixelType)
            frame = self._convert_to_bgr(
                st_frame.pBufAddr, frame_len, w, h, src_type
            )
            if frame is not None:
                self._size = (w, h)
            return (frame is not None), frame
        finally:
            # 与 MV_CC_GetImageBuffer 配套，释放数据指针权限
            try:
                self._cam.MV_CC_FreeImageBuffer(st_frame)
            except Exception:
                pass

    def _convert_to_bgr(self, src_ptr, src_len, w, h, src_type):
        """把任意像素格式帧经 SDK 转换为 BGR8，返回 numpy 数组或 None"""
        if w <= 0 or h <= 0 or src_len <= 0:
            return None
        dst_size = w * h * 3
        # 按尺寸复用输出缓存，避免每帧重新分配大块内存
        if self._cvt_buf is None or self._cvt_buf_size < dst_size:
            self._cvt_buf = (c_ubyte * dst_size)()
            self._cvt_buf_size = dst_size
        dst_buf = self._cvt_buf
        cvt = MV_CC_PIXEL_CONVERT_PARAM()
        cvt.nWidth = w
        cvt.nHeight = h
        cvt.enSrcPixelType = src_type
        cvt.pSrcData = src_ptr
        cvt.nSrcDataLen = src_len
        cvt.enDstPixelType = PixelType_Gvsp_BGR8_Packed
        cvt.pDstBuffer = dst_buf
        cvt.nDstBufferSize = dst_size
        try:
            ret = self._cam.MV_CC_ConvertPixelType(cvt)
        except Exception:
            return None
        if ret != 0:
            return None
        n = int(cvt.nDstLen) if cvt.nDstLen else dst_size
        try:
            arr = np.frombuffer(dst_buf, dtype=np.uint8)[:n]
            return arr.reshape(h, w, 3).copy()
        except Exception:
            return None
