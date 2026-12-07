# MvImport — 海康 MVS 工业相机 SDK 的 Python 绑定

本目录为海康威视 **MVS（Machine Vision Software）工业相机 SDK** 提供的官方
Python 绑定文件，由开发工具链从 SDK 安装目录拷入，随项目一起分发，
使目标机无需单独安装 MVS 即可通过 `MvCameraControl.dll` 取流。

## 来源

| 项 | 值 |
|---|---|
| SDK | MVS 4.6.1 / 工业相机 SDK 4.7.0.3（Build 20250924） |
| 安装路径 | `C:\Program Files (x86)\MVS` |
| 源目录 | `C:\Program Files (x86)\MVS\Development\Samples\Python\MvImport` |
| 运行时 DLL | `C:\Program Files (x86)\Common Files\MVS\Runtime\Win32_i86\MvCameraControl.dll`（32 位）/ `Win64_x64`（64 位） |

## 内容

- `MvCameraControl_class.py` — ctypes 封装主类 `MvCamera`（含全部 API）
- `CameraParams_const.py` / `CameraParams_header.py` — 参数常量与结构体
- `PixelType_header.py` — 像素格式枚举
- `MvErrorDefine_const.py` / `MvISPErrorDefine_const.py` — 错误码
- `__init__.py` — 包导出

> 注意：本版本 SDK 的绑定中**没有** `PixelType_const.py` 与
> `MvCameraControlType`（旧版有），像素常量定义在 `PixelType_header.py` 内。

## 加载方式

`hik_camera.py` 会在导入时：
1. 根据 Python 位数把对应 `Runtime` 目录加入 DLL 搜索路径（`os.add_dll_directory` + `PATH`）；
2. 把本项目 `MvImport` 目录加入 `sys.path`，然后 `from MvCameraControl_class import ...`；
3. PyInstaller 打包时该目录作为 datas 放到 `_MEIPASS/MvImport`，运行时同样可用。

## 升级方式

若需升级 SDK：将新版 `Development/Samples/Python/MvImport` 整个目录覆盖本目录，
并同步更新 `ROI_Tool.spec` 中运行时 DLL 的打包逻辑（一般无需改动）。
