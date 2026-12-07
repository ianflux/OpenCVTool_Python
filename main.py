"""
OpenCV ROI Tool
- tkinter + OpenCV based image processing tool
- Mouse drag ROI selection
- Binarization, template matching, save ROI with coordinates
"""

import cv2
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk
import os
import queue
import re
import struct
import sys
import threading
import time
import hik_camera
from ocr_mixin import OcrMixin
from match_mixin import MatchMixin

# 稳定基础目录：源码运行取脚本目录；打包成 exe 时取 exe 所在目录
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")
RECORDING_DIR = os.path.join(BASE_DIR, "recordings")


class ROITool(OcrMixin, MatchMixin):
    """ROI selection tool"""

    # ---- 缩放参数 ----
    ZOOM_IN_FACTOR = 1.1
    ZOOM_OUT_FACTOR = 0.9
    ZOOM_MIN = 0.02
    ZOOM_MAX = 20.0
    # ---- 画布视口兜底尺寸（未布局时） ----
    CANVAS_FALLBACK_W = 900
    CANVAS_FALLBACK_H = 600
    # ---- 预览调度 ----
    PREVIEW_TARGET_MS = 33
    PREVIEW_MIN_DELAY_MS = 5

    def __init__(self, root):
        self.root = root
        self.root.title("OpenCV ROI Tool")
        self.root.geometry("1200x700")
        self.root.minsize(900, 500)

        # ---------- 状态变量 ----------
        self.original_img = None       # 原始 OpenCV 图像 (BGR)
        self.display_img = None        # 当前显示的 OpenCV 图像 (BGR)
        self.display_pil = None        # 当前显示的 PIL 图像
        self.tk_image = None           # tkinter PhotoImage

        # ROI 框选状态
        self.roi_start = None          # (x, y) 起点
        self.roi_end = None            # (x, y) 终点
        self.roi_rect_id = None        # canvas 矩形 ID
        self.is_dragging = False

        # 缩放相关
        self.scale_factor = 1.0
        self._img_offset = (0, 0)
        self._canvas_img_id = None     # 主画布图像 item（复用避免闪烁）

        # 拖拽起始画布坐标
        self._drag_start_canvas = None

        # 当前文件路径
        self.current_path = None

        # 备份图像（用于还原）
        self.backup_img = None

        # 模板匹配
        self.template_img = None       # OpenCV 模板图像 (BGR)
        self.template_path = None
        self.template_coords = None    # 模板对应 roi.ini 坐标记录（加载本地模板时核对）
        self._match_rect_ids = []      # canvas 上匹配结果的矩形 ID 列表

        # ---------- OCR ----------
        self.ocr_result_text = None
        self._find_tesseract()

        # ---------- 实时取流 (VideoCapture) ----------
        self._live_cap = None          # 当前取流使用的 VideoCapture 句柄
        self._live_running = False     # 取流循环是否在运行
        self._live_after_id = None     # after 定时器 ID
        self._live_source_desc = None  # 取流来源描述 (index n / "设备名")
        self._live_warmup = 0          # 预热帧计数（丢弃开头若干帧，首帧常黑屏）
        self._live_last_frame_time = 0.0  # 最近一次收到帧的时间戳（用于断流提示）
        self._live_black_warned = False  # 是否已提示黑帧（恢复后自动复位）
        self._live_frame_bgr = None    # 最近一帧实时画面（BGR），用于缩放重绘
        self._live_thread = None       # 后台读帧线程
        self._live_queue = None        # 帧队列（读线程 → UI，只保留最新）
        self._live_stop = None         # 读线程停止事件

        # ---------- 录像 (VideoWriter) ----------
        self._rec_writer = None        # 录像 VideoWriter
        self._rec_running = False      # 是否正在录像
        self._rec_path = None          # 录像文件路径
        self._rec_fps = 30.0           # 录像帧率
        self._rec_frames = 0           # 已写入帧数
        self._rec_start_time = 0.0     # 开始录像时间戳
        self._live_frame_size = None   # 当前实时帧尺寸 (w, h)

        # ---------- 构建 UI ----------
        self._setup_style()
        self._build_ui()

        # ---------- 快捷键绑定 ----------
        self.root.bind("<Control-o>", lambda e: self.load_image())
        self.root.bind("<Control-s>", lambda e: self.save_roi())
        self.root.bind("<Control-r>", lambda e: self.reset())
        self.root.bind("<Escape>", lambda e: self.reset())

    # ================================================================
    #  UI 构建
    # ================================================================
    def _setup_style(self):
        """Configure UI theme style — clean neutral light"""
        style = ttk.Style()
        available = style.theme_names()
        if "clam" in available:
            style.theme_use("clam")
        elif "vista" in available:
            style.theme_use("vista")

        # ── Color palette (neutral cool, easy on eyes) ──
        BG = "#f0f2f5"          # 冷调浅灰基底
        CARD = "#ffffff"         # 纯白卡片
        CARD_HOVER = "#e8ecf1"  # 卡片悬停
        ACCENT = "#3b82f6"      # 蓝色 (blue)
        TEXT = "#1e293b"        # 深灰蓝文字
        TEXT_SEC = "#64748b"    # 次要文字
        BORDER = "#d4dae2"      # 灰边框
        INPUT_BG = "#fafbfc"    # 输入框背景
        self.root.configure(bg=BG)

        # ── 全局 ──
        style.configure(".", font=("Segoe UI", 9), background=BG, foreground=TEXT)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("TFrame", background=BG)
        style.configure("TLabelFrame", background=BG, foreground=ACCENT,
                        font=("Segoe UI", 9, "bold"), relief=tk.FLAT,
                        borderwidth=0)

        # ── 按钮 ──
        style.configure("TButton",
                        background=CARD, foreground=TEXT,
                        padding=(12, 5), borderwidth=1,
                        relief=tk.FLAT, focusthickness=0)
        style.map("TButton",
                  background=[("active", CARD_HOVER), ("pressed", "#dce0e8")],
                  relief=[("pressed", tk.FLAT)])

        # 小按钮（缩放）
        style.configure("Zoom.TButton", padding=(6, 2), width=4,
                        font=("Segoe UI", 10))

        # ── Notebook / Tab ──
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab",
                        padding=(14, 5),
                        font=("Segoe UI", 9),
                        background="#e2e6ec",
                        foreground=TEXT_SEC,
                        borderwidth=0)
        style.map("TNotebook.Tab",
                  background=[("selected", CARD)],
                  foreground=[("selected", ACCENT)],
                  lightcolor=[("selected", CARD)])

        # ── 下拉框 ──
        style.configure("TCombobox",
                        fieldbackground=INPUT_BG,
                        background=CARD,
                        foreground=TEXT,
                        arrowcolor=ACCENT,
                        borderwidth=1,
                        relief=tk.FLAT)

        # ── 滚动条 ──
        style.configure("Vertical.TScrollbar", borderwidth=0, relief=tk.FLAT,
                        background=CARD, troughcolor=BG, arrowcolor=TEXT_SEC)
        style.configure("Horizontal.TScrollbar", borderwidth=0, relief=tk.FLAT,
                        background=CARD, troughcolor=BG, arrowcolor=TEXT_SEC)

        # ── 分隔线 ──
        style.configure("TSeparator", background=BORDER)

    def _build_ui(self):
        """Build the UI layout"""
        # Main layout: left/right split
        main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        # ---------- 左侧：图像显示区 (带滚动条) ----------
        left_frame = ttk.Frame(main_pane)
        main_pane.add(left_frame, weight=3)

        # 常驻缩放工具条（任何标签页均可见，实时预览也可用）
        zoom_toolbar = ttk.Frame(left_frame)
        zoom_toolbar.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(zoom_toolbar, text="🔍-", style="Zoom.TButton",
                   command=self._zoom_out).pack(side=tk.LEFT, padx=(0, 2))
        ttk.Button(zoom_toolbar, text="🔍+", style="Zoom.TButton",
                   command=self._zoom_in).pack(side=tk.LEFT, padx=2)
        ttk.Button(zoom_toolbar, text="1:1", style="Zoom.TButton",
                   command=self._zoom_reset).pack(side=tk.LEFT, padx=2)
        self.zoom_label = ttk.Label(zoom_toolbar, text="100%",
                                    foreground="#3b82f6",
                                    font=("Segoe UI", 10, "bold"))
        self.zoom_label.pack(side=tk.LEFT, padx=(8, 2))
        ttk.Label(zoom_toolbar, text="滚轮缩放 · Ctrl+滚轮",
                  foreground="#94a3b8",
                  font=("Segoe UI", 8)).pack(side=tk.RIGHT, padx=(0, 2))

        # 带滚动条的容器 (grid 布局确保滚动条紧贴画布边缘)
        canvas_container = ttk.Frame(left_frame)
        canvas_container.pack(fill=tk.BOTH, expand=True)
        canvas_container.grid_rowconfigure(0, weight=1)
        canvas_container.grid_columnconfigure(0, weight=1)

        h_scroll = ttk.Scrollbar(canvas_container, orient=tk.HORIZONTAL)
        v_scroll = ttk.Scrollbar(canvas_container, orient=tk.VERTICAL)

        self.canvas = tk.Canvas(
            canvas_container, bg="#eef0f4", highlightthickness=0,
            xscrollcommand=h_scroll.set, yscrollcommand=v_scroll.set
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")

        h_scroll.config(command=self.canvas.xview)
        v_scroll.config(command=self.canvas.yview)
        h_scroll.grid(row=1, column=0, sticky="ew")
        v_scroll.grid(row=0, column=1, sticky="ns")

        # 画布提示文字
        self.canvas.create_text(
            400, 280,
            text="📷 Open an image to start",
            fill="#a8b2c0",
            font=("Segoe UI", 18),
            tags="hint",
            anchor=tk.CENTER
        )
        self.canvas.create_text(
            400, 320,
            text="Shortcut Ctrl+O  ·  Supports jpg/png/bmp/tiff/webp",
            fill="#b8c2d0",
            font=("Segoe UI", 11),
            tags="hint_sub",
            anchor=tk.CENTER
        )

        # 鼠标事件
        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)

        # 滚轮缩放 (Windows / Linux)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<Control-MouseWheel>", self._on_mousewheel)
        # 快捷键
        self.root.bind("<Control-plus>", lambda e: self._zoom_in())
        self.root.bind("<Control-minus>", lambda e: self._zoom_out())
        self.root.bind("<Control-0>", lambda e: self._zoom_reset())

        # ---------- 右侧：控制面板 (使用 Notebook 分页) ----------
        right_frame = ttk.Frame(main_pane, width=290)
        main_pane.add(right_frame, weight=0)

        notebook = ttk.Notebook(right_frame)
        notebook.pack(fill=tk.BOTH, expand=True)

        # ========== Tab 1: 相机 (单帧抓取) ==========
        tab_camera = ttk.Frame(notebook, padding=8)
        notebook.add(tab_camera, text="📷 Camera")

        # 相机来源（索引 或 DirectShow 设备名）
        cam_idx_frame = ttk.Frame(tab_camera)
        cam_idx_frame.pack(fill=tk.X, pady=2)
        ttk.Label(cam_idx_frame, text="Camera:", width=10).pack(side=tk.LEFT)
        self.camera_idx_var = tk.StringVar(value="0")
        self.camera_idx_combo = ttk.Combobox(
            cam_idx_frame, textvariable=self.camera_idx_var,
            values=[str(i) for i in range(10)], width=18
        )
        self.camera_idx_combo.pack(side=tk.LEFT)
        ttk.Button(cam_idx_frame, text="🔍 Scan", style="Zoom.TButton",
                   command=self._scan_devices).pack(side=tk.RIGHT)

        # 分辨率设置
        res_frame = ttk.Frame(tab_camera)
        res_frame.pack(fill=tk.X, pady=2)
        ttk.Label(res_frame, text="Resolution:", width=10).pack(side=tk.LEFT)
        self.camera_res_var = tk.StringVar(value="Camera Default")
        self.camera_res_combo = ttk.Combobox(
            res_frame, textvariable=self.camera_res_var,
            values=["Camera Default", "4024x3036", "2592x1944", "1920x1080",
                    "1280x720", "800x600", "640x480", "320x240"],
            width=14
        )
        self.camera_res_combo.pack(side=tk.LEFT)

        # 取流 / 抓帧 / 识别按钮
        cam_btn_frame = ttk.Frame(tab_camera)
        cam_btn_frame.pack(fill=tk.X, pady=4)
        self.camera_preview_btn = ttk.Button(
            cam_btn_frame, text="▶ Start Preview",
            command=self.start_preview)
        self.camera_preview_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        self.camera_grab_btn = ttk.Button(
            cam_btn_frame, text="⏺ Snapshot",
            command=self._grab_live_frame, state=tk.DISABLED)
        self.camera_grab_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))

        # 录像控制（需先 Start Preview 才能启用）
        rec_frame = ttk.Frame(tab_camera)
        rec_frame.pack(fill=tk.X, pady=2)
        self.camera_rec_btn = ttk.Button(
            rec_frame, text="⏺ Record Video",
            command=self._toggle_recording, state=tk.DISABLED)
        self.camera_rec_btn.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.camera_rec_info_var = tk.StringVar(value="录像：未开始")
        ttk.Label(rec_frame, textvariable=self.camera_rec_info_var,
                  foreground="#64748b", width=34).pack(side=tk.LEFT, padx=(4, 0))

        # 状态显示
        status_frame = ttk.LabelFrame(tab_camera, text="Camera Status", padding=4)
        status_frame.pack(fill=tk.X, pady=2)
        self.camera_status_var = tk.StringVar(
            value="Ready. Select a camera and click ▶ Start Preview."
        )
        self.camera_status_label = ttk.Label(
            status_frame, textvariable=self.camera_status_var,
            wraplength=260, justify=tk.LEFT, foreground="#64748b"
        )
        self.camera_status_label.pack(fill=tk.X)

        # 说明
        tip = ttk.Label(
            tab_camera,
            text="💡 ▶ Start Preview 用海康 SDK 连续取流显示\n"
                 "      （SDK 不可用时自动回退 OpenCV）。\n"
                 "   ⏺ Snapshot 抓取当前帧进入处理流程，并自动保存到\n"
                 "      snapshots/ 目录（仅取流中可用）。\n"
                 "   ⏺ Record Video 在预览中录制视频（需先 Start Preview），\n"
                 "      保存到 recordings/ 目录，再点一次即停止。\n"
                 " Scan 优先枚举海康 SDK 设备（Hik#n: 型号），\n"
                 "      无海康设备时回退 DirectShow。\n"
                 "输入框支持海康设备项、相机索引或设备名。",
            foreground="#94a3b8", wraplength=260, justify=tk.LEFT,
            font=("Segoe UI", 8)
        )
        tip.pack(fill=tk.X, pady=(6, 0))

        # ========== Tab 2: 基本 (文件 + ROI + 处理) ==========
        tab_file = ttk.Frame(notebook, padding=8)
        notebook.add(tab_file, text="📁 Basic")

        # 文件操作
        ttk.Button(tab_file, text="📂 Open Image (Ctrl+O)", command=self.load_image).pack(fill=tk.X, pady=2)
        ttk.Button(tab_file, text="💾 Save ROI (Ctrl+S)", command=self.save_roi).pack(fill=tk.X, pady=2)
        ttk.Button(tab_file, text="🗑️ Reset (Ctrl+R)", command=self.reset).pack(fill=tk.X, pady=2)

        ttk.Separator(tab_file, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)

        # ROI 信息（用表格风格展示）
        self.roi_info_vars = {}
        info_labels = [
            ("X:", "start_x", "0"),
            ("Y:", "start_y", "0"),
            ("W:", "width", "0"),
            ("H:", "height", "0"),
            ("Zoom:", "scale", "1.00x"),
        ]
        info_grid = ttk.Frame(tab_file)
        info_grid.pack(fill=tk.X, pady=2)
        for i, (label, key, default) in enumerate(info_labels):
            row, col = i // 3, (i % 3) * 2
            ttk.Label(info_grid, text=label, font=("Segoe UI", 8),
                      foreground="#64748b").grid(row=row, column=col, sticky=tk.W, padx=(0, 2))
            v = tk.StringVar(value=default)
            ttk.Label(info_grid, textvariable=v, font=("Segoe UI", 8, "bold"),
                      foreground="#3b82f6").grid(row=row, column=col+1, sticky=tk.W, padx=(0, 8))
            self.roi_info_vars[key] = v

        ttk.Separator(tab_file, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)

        # 二值化
        ttk.Label(tab_file, text="Threshold:").pack(anchor=tk.W)
        binary_frame = ttk.Frame(tab_file)
        binary_frame.pack(fill=tk.X, pady=2)

        self.threshold_var = tk.IntVar(value=127)
        threshold_scale = ttk.Scale(
            binary_frame, from_=0, to=255, variable=self.threshold_var,
            orient=tk.HORIZONTAL, command=self._on_threshold_change
        )
        threshold_scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(binary_frame, text="−", style="Zoom.TButton",
                   command=self._threshold_decrease).pack(side=tk.LEFT, padx=(4, 1))
        self.threshold_label = ttk.Label(binary_frame, text="127", width=3)
        self.threshold_label.pack(side=tk.LEFT, padx=(1, 1))
        ttk.Button(binary_frame, text="+", style="Zoom.TButton",
                   command=self._threshold_increase).pack(side=tk.LEFT, padx=(1, 0))

        btn_binary = ttk.Frame(tab_file)
        btn_binary.pack(fill=tk.X, pady=2)
        ttk.Button(btn_binary, text="⚫ Binarize", command=self.binarize_image).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        ttk.Button(btn_binary, text="🔄 Restore", command=self.restore_image).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(2, 0))

        ttk.Separator(tab_file, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)

        # ROI 预览
        ttk.Label(tab_file, text="ROI Preview:").pack(anchor=tk.W)
        self.preview_canvas = tk.Canvas(tab_file, bg="#eef0f4", highlightthickness=0, relief=tk.GROOVE, borderwidth=1)
        self.preview_canvas.pack(fill=tk.BOTH, expand=True, pady=2)
        self.preview_canvas.create_text(
            140, 100, text="No preview", fill="#a8b2c0",
            font=("Segoe UI", 11), tags="prev_hint", anchor=tk.CENTER
        )

        # ========== Tab 3: 匹配 ==========
        tab_match = ttk.Frame(notebook, padding=8)
        notebook.add(tab_match, text="🔍 Match")

        # 模板来源
        ttk.Button(tab_match, text="📐 Get Template from ROI", command=self.roi_to_template).pack(fill=tk.X, pady=2)
        ttk.Button(tab_match, text="📂 Load Template", command=self.load_template).pack(fill=tk.X, pady=2)

        # 模板预览
        ttk.Label(tab_match, text="Template Preview:").pack(anchor=tk.W, pady=(5, 0))
        self.template_canvas = tk.Canvas(tab_match, bg="#eef0f4", height=80, highlightthickness=0, relief=tk.GROOVE, borderwidth=1)
        self.template_canvas.pack(fill=tk.X, pady=2)
        self.template_canvas.create_text(
            120, 40, text="No template", fill="#a8b2c0",
            font=("Segoe UI", 10), tags="tpl_hint", anchor=tk.CENTER
        )

        ttk.Separator(tab_match, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)

        # 匹配参数
        param_frame = ttk.Frame(tab_match)
        param_frame.pack(fill=tk.X, pady=2)
        ttk.Label(param_frame, text="Method:", width=7).pack(side=tk.LEFT)
        self.match_method_var = tk.StringVar(value="TM_CCOEFF_NORMED")
        method_combo = ttk.Combobox(
            param_frame, textvariable=self.match_method_var, state="readonly",
            values=["TM_CCOEFF_NORMED", "TM_CCORR_NORMED", "TM_SQDIFF_NORMED"]
        )
        method_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)

        thresh_frame = ttk.Frame(tab_match)
        thresh_frame.pack(fill=tk.X, pady=2)
        ttk.Label(thresh_frame, text="Thresh:", width=7).pack(side=tk.LEFT)
        self.match_thresh_var = tk.DoubleVar(value=0.8)
        match_thresh_scale = ttk.Scale(
            thresh_frame, from_=0.0, to=1.0, variable=self.match_thresh_var,
            orient=tk.HORIZONTAL, command=self._on_match_thresh_change
        )
        match_thresh_scale.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)
        ttk.Button(thresh_frame, text="−", style="Zoom.TButton",
                   command=self._match_thresh_decrease).pack(side=tk.LEFT, padx=(0, 1))
        self.match_thresh_label = ttk.Label(thresh_frame, text="0.80", width=4)
        self.match_thresh_label.pack(side=tk.LEFT, padx=(1, 1))
        ttk.Button(thresh_frame, text="+", style="Zoom.TButton",
                   command=self._match_thresh_increase).pack(side=tk.LEFT, padx=(1, 0))

        # 位置核对（按 roi.ini 基准坐标，像素容差内判为目标 UUT）
        pos_frame = ttk.Frame(tab_match)
        pos_frame.pack(fill=tk.X, pady=2)
        self.match_pos_check_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            pos_frame, text="核对位置(基准坐标)",
            variable=self.match_pos_check_var
        ).pack(side=tk.LEFT)
        ttk.Label(pos_frame, text="容差(px):").pack(side=tk.LEFT, padx=(6, 2))
        self.match_pos_tol_var = tk.IntVar(value=30)
        ttk.Spinbox(
            pos_frame, from_=0, to=9999, width=6,
            textvariable=self.match_pos_tol_var
        ).pack(side=tk.LEFT)

        ttk.Separator(tab_match, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)

        ttk.Button(tab_match, text="🔍 Start Match", command=self.match_template).pack(fill=tk.X, pady=2)
        ttk.Button(tab_match, text="🗑️ Clear Results", command=self.clear_match).pack(fill=tk.X, pady=2)

        # Match result display area
        result_frame = ttk.LabelFrame(tab_match, text="Match Results", padding=4)
        result_frame.pack(fill=tk.BOTH, expand=True, pady=2)

        self.match_result_var = tk.StringVar(value="No match")
        self.match_result_text = tk.Text(
            result_frame, height=6, width=30,
            wrap=tk.WORD, font=("Consolas", 10),
            bg="#f8f9fc", fg="#3b82f6", relief=tk.FLAT,
            borderwidth=0, padx=4, pady=4,
            state=tk.DISABLED
        )
        self.match_result_text.pack(fill=tk.BOTH, expand=True)
        self._set_match_result("No match")

        # ========== Tab 4: OCR ==========
        tab_ocr = ttk.Frame(notebook, padding=8)
        notebook.add(tab_ocr, text="📝 OCR")

        # Tesseract status
        ocr_status_frame = ttk.Frame(tab_ocr)
        ocr_status_frame.pack(fill=tk.X, pady=2)
        ttk.Label(ocr_status_frame, text="Tesseract:", width=10).pack(side=tk.LEFT)
        self.ocr_status_var = tk.StringVar(value="Ready" if self._tesseract_ok else "Not found")
        ocr_status_label = ttk.Label(
            ocr_status_frame, textvariable=self.ocr_status_var,
            foreground="#059669" if self._tesseract_ok else "#dc2626",
            font=("Segoe UI", 9, "bold")
        )
        ocr_status_label.pack(side=tk.LEFT)

        # Language selection
        lang_frame = ttk.Frame(tab_ocr)
        lang_frame.pack(fill=tk.X, pady=2)
        ttk.Label(lang_frame, text="Language:", width=10).pack(side=tk.LEFT)
        self.ocr_lang_var = tk.StringVar(value="eng")
        lang_combo = ttk.Combobox(
            lang_frame, textvariable=self.ocr_lang_var, state="readonly",
            values=["eng", "chi_sim", "chi_tra", "jpn", "kor", "fra", "deu", "spa"],
            width=12
        )
        lang_combo.pack(side=tk.LEFT)

        ttk.Separator(tab_ocr, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)

        # OCR buttons
        ocr_btn_frame = ttk.Frame(tab_ocr)
        ocr_btn_frame.pack(fill=tk.X, pady=2)
        ttk.Button(ocr_btn_frame, text="🔍 OCR on ROI",
                   command=self.ocr_on_roi).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        ttk.Button(ocr_btn_frame, text="📄 OCR Full Image",
                   command=self.ocr_full_image).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(2, 0))

        # OCR preprocessing options
        preproc_frame = ttk.Frame(tab_ocr)
        preproc_frame.pack(fill=tk.X, pady=2)
        self.ocr_preprocess_var = tk.StringVar(value="None")
        ttk.Label(preproc_frame, text="Preprocess:", width=10).pack(side=tk.LEFT)
        preproc_combo = ttk.Combobox(
            preproc_frame, textvariable=self.ocr_preprocess_var, state="readonly",
            values=["None", "Grayscale", "Threshold", "Invert", "Thresh+Invert"],
            width=14
        )
        preproc_combo.pack(side=tk.LEFT)

        ttk.Separator(tab_ocr, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)

        # OCR result display
        ocr_result_frame = ttk.LabelFrame(tab_ocr, text="OCR Result", padding=4)
        ocr_result_frame.pack(fill=tk.BOTH, expand=True, pady=2)

        self.ocr_result_text = tk.Text(
            ocr_result_frame, height=8, width=30,
            wrap=tk.WORD, font=("Consolas", 11),
            bg="#f8f9fc", fg="#1e293b", relief=tk.FLAT,
            borderwidth=0, padx=4, pady=4
        )
        self.ocr_result_text.pack(fill=tk.BOTH, expand=True)
        self.ocr_result_text.insert("1.0", "Click OCR on ROI or OCR Full Image to start...")

        # Copy button
        ttk.Button(tab_ocr, text="📋 Copy to Clipboard",
                   command=self._ocr_copy).pack(fill=tk.X, pady=2)

    # ================================================================
    #  Canvas 事件
    # ================================================================
    # ================================================================
    #  坐标转换
    # ================================================================
    def _canvas_to_image_coords(self, cx, cy):
        """将 Canvas 坐标转换为原始图像的像素坐标

        Args:
            cx, cy: Canvas 上的坐标

        Returns:
            (ix, iy): 原始图像上的像素坐标，或 None（如果不在图片范围内）
        """
        if self.original_img is None or not hasattr(self, '_img_offset'):
            return None

        x_off, y_off = self._img_offset

        # 减去图片偏移，得到图片显示区域的坐标
        ix = cx - x_off
        iy = cy - y_off

        # 检查是否在图片显示范围内
        if ix < 0 or iy < 0:
            return None

        # 获取显示图片的尺寸
        if self.display_pil is None:
            return None

        # 缩放后的图片尺寸
        disp_w = int(self.display_pil.size[0] * self.scale_factor)
        disp_h = int(self.display_pil.size[1] * self.scale_factor)

        if ix >= disp_w or iy >= disp_h:
            return None

        # 映射回原始图像像素坐标
        px = int(round(ix / self.scale_factor))
        py = int(round(iy / self.scale_factor))

        # 边界保护
        img_h, img_w = self.original_img.shape[:2]
        px = max(0, min(px, img_w - 1))
        py = max(0, min(py, img_h - 1))

        return (px, py)

    # ================================================================
    #  Canvas 事件
    # ================================================================
    def _on_mouse_down(self, event):
        """鼠标按下：记录起点（图像坐标）"""
        if self.original_img is None:
            return
        # 将视口坐标转为画布坐标（支持滚动条偏移）
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        img_coord = self._canvas_to_image_coords(cx, cy)
        if img_coord is None:
            return
        self.roi_start = img_coord  # 存储图像坐标
        self.roi_end = None
        self.is_dragging = True

        # 记录画布坐标用于绘制矩形
        self._drag_start_canvas = (cx, cy)

        # 清除旧矩形
        if self.roi_rect_id:
            self.canvas.delete(self.roi_rect_id)

        # 画临时矩形（用画布坐标）
        self.roi_rect_id = self.canvas.create_rectangle(
            cx, cy, cx, cy,
            outline="#3b82f6", width=2, dash=(4, 2)
        )

    def _on_mouse_move(self, event):
        """鼠标拖拽：更新矩形"""
        if not self.is_dragging or self.roi_start is None:
            return
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        self.roi_end = self._canvas_to_image_coords(cx, cy)
        if self.roi_end is None:
            return
        # 矩形框用画布坐标绘制
        if hasattr(self, '_drag_start_canvas'):
            self.canvas.coords(self.roi_rect_id,
                               self._drag_start_canvas[0], self._drag_start_canvas[1],
                               cx, cy)

    def _on_mouse_up(self, event):
        """鼠标释放：确定 ROI"""
        if not self.is_dragging:
            return
        self.is_dragging = False
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        img_coord = self._canvas_to_image_coords(cx, cy)
        if img_coord is not None:
            self.roi_end = img_coord
        self._update_roi_info()

    # ================================================================
    #  ROI 信息更新
    # ================================================================
    def _update_roi_info(self):
        """更新 ROI 坐标信息并刷新预览"""
        if self.roi_start is None or self.roi_end is None or self.original_img is None:
            return

        x1, y1 = self.roi_start
        x2, y2 = self.roi_end

        # 归一化：保证 x1<x2, y1<y2
        rx1, rx2 = min(x1, x2), max(x1, x2)
        ry1, ry2 = min(y1, y2), max(y1, y2)
        w = rx2 - rx1
        h = ry2 - ry1

        if w < 2 or h < 2:
            return

        # 此时 rx1, ry1, w, h 已经是原始图像像素坐标，无需再转换
        ox1, oy1, ow, oh = rx1, ry1, w, h

        # 边界保护
        img_h, img_w = self.original_img.shape[:2]
        ox1 = max(0, min(ox1, img_w - 1))
        oy1 = max(0, min(oy1, img_h - 1))
        ow = min(ow, img_w - ox1)
        oh = min(oh, img_h - oy1)

        # 更新显示
        self.roi_info_vars["start_x"].set(str(ox1))
        self.roi_info_vars["start_y"].set(str(oy1))
        self.roi_info_vars["width"].set(str(ow))
        self.roi_info_vars["height"].set(str(oh))
        self.roi_info_vars["scale"].set(f"{self.scale_factor:.2f}x")

        # 更新预览
        self._update_preview(ox1, oy1, ow, oh)

    def _update_preview(self, x, y, w, h):
        """在预览区域显示 ROI 裁剪结果"""
        if self.original_img is None or w < 1 or h < 1:
            return

        roi = self.original_img[y:y+h, x:x+w]
        if roi.size == 0:
            return

        # BGR -> RGB
        roi_rgb = cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)
        pil_roi = Image.fromarray(roi_rgb)

        # 缩放预览，撑满 preview canvas
        pw = self.preview_canvas.winfo_width()
        ph = self.preview_canvas.winfo_height()
        if pw < 10 or ph < 10:
            pw, ph = 260, 200

        pil_roi.thumbnail((pw, ph), Image.LANCZOS)
        tk_roi = ImageTk.PhotoImage(pil_roi)

        self.preview_canvas.delete("all")
        self.preview_canvas.create_image(pw // 2, ph // 2, image=tk_roi, anchor=tk.CENTER)
        self.preview_canvas.image = tk_roi  # 保持引用

    # ================================================================
    #  缩放控制
    # ================================================================
    def _on_mousewheel(self, event):
        """鼠标滚轮缩放（普通图像或实时预览均可）"""
        if self.original_img is None and self._live_frame_bgr is None:
            return
        # Windows: event.delta 通常为 ±120
        factor = self.ZOOM_IN_FACTOR if event.delta > 0 else self.ZOOM_OUT_FACTOR
        self._apply_zoom(factor)

    def _zoom_in(self):
        """放大"""
        self._apply_zoom(self.ZOOM_IN_FACTOR)

    def _zoom_out(self):
        """缩小"""
        self._apply_zoom(self.ZOOM_OUT_FACTOR)

    def _zoom_reset(self):
        """重置为 1:1 原始大小"""
        self.scale_factor = 1.0
        self.zoom_label.config(text="100%")
        self.roi_info_vars["scale"].set("1.00x")
        if self.original_img is not None or self._live_frame_bgr is not None:
            self._redisplay_current()

    def _apply_zoom(self, factor):
        """应用缩放因子（对普通图像或实时预览帧生效）"""
        new_scale = self.scale_factor * factor
        # 限制缩放范围
        new_scale = max(self.ZOOM_MIN, min(new_scale, self.ZOOM_MAX))
        if abs(new_scale - self.scale_factor) < 0.001:
            return
        self.scale_factor = new_scale
        self._redisplay_current()

    # ================================================================
    #  核心功能
    # ================================================================
    def load_image(self, path=None):
        """加载图片"""
        if not path:
            path = filedialog.askopenfilename(
                title="Select Image",
                filetypes=[
                    ("Image files", "*.jpg *.jpeg *.png *.bmp *.tiff *.webp"),
                    ("All files", "*.*")
                ]
            )
            if not path:
                return

        img = cv2.imread(path)
        if img is None:
            messagebox.showerror("Error", f"Cannot load image:\n{path}")
            return

        self.original_img = img
        self.backup_img = img.copy()  # 保存备份用于还原
        self.current_path = path
        self.scale_factor = 1.0      # 重置缩放

        # 更新窗口标题
        base = os.path.basename(path)
        self.root.title(f"OpenCV ROI Tool - {base} ({img.shape[1]}x{img.shape[0]})")

        self.reset()
        self._display_image()

    def _render_frame(self, bgr):
        """将一帧 BGR 图像按当前缩放比渲染到主 Canvas。

        复用同一个图像 item（itemconfig 换图），避免 delete+create 造成的闪烁。
        """
        if bgr is None:
            return
        img_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        self.display_pil = Image.fromarray(img_rgb)
        iw, ih = self.display_pil.size

        # 按缩放比缩放；实时预览用较快插值，静态图用高质量 LANCZOS
        resample = Image.BILINEAR if self._live_running else Image.LANCZOS
        if abs(self.scale_factor - 1.0) > 0.001:
            new_w = max(1, int(iw * self.scale_factor))
            new_h = max(1, int(ih * self.scale_factor))
            resized = self.display_pil.resize((new_w, new_h), resample)
            self.tk_image = ImageTk.PhotoImage(resized)
            sw, sh = new_w, new_h
        else:
            self.tk_image = ImageTk.PhotoImage(self.display_pil)
            sw, sh = iw, ih

        # 只移除覆盖层（匹配框、ROI 矩形），保留图像 item 避免闪烁
        for rid in list(self._match_rect_ids):
            try:
                self.canvas.delete(rid)
            except Exception:
                pass
        self._match_rect_ids = []
        if self.roi_rect_id:
            try:
                self.canvas.delete(self.roi_rect_id)
            except Exception:
                pass
            self.roi_rect_id = None

        # 画布视口大小（避免每帧 update_idletasks 拖慢刷新）
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw < 2 or ch < 2:
            cw, ch = self.CANVAS_FALLBACK_W, self.CANVAS_FALLBACK_H

        # 图片小于视口时居中，否则左上角对齐
        if sw <= cw and sh <= ch:
            x_off = (cw - sw) // 2
            y_off = (ch - sh) // 2
            self._img_offset = (x_off, y_off)
            self.canvas.config(scrollregion=(0, 0, cw, ch))
        else:
            x_off, y_off = 0, 0
            self._img_offset = (0, 0)
            self.canvas.config(scrollregion=(0, 0, sw, sh))

        # 复用图像 item：不存在时才新建，否则仅换图 + 移动
        try:
            if self._canvas_img_id is None or self.canvas.type(self._canvas_img_id) != "image":
                self._canvas_img_id = self.canvas.create_image(
                    x_off, y_off, image=self.tk_image, anchor=tk.NW, tags="img")
            else:
                self.canvas.coords(self._canvas_img_id, x_off, y_off)
                self.canvas.itemconfig(self._canvas_img_id, image=self.tk_image)
        except Exception:
            self._canvas_img_id = self.canvas.create_image(
                x_off, y_off, image=self.tk_image, anchor=tk.NW, tags="img")

        # 更新缩放显示
        self.zoom_label.config(text=f"{self.scale_factor*100:.0f}%")
        self.roi_info_vars["scale"].set(f"{self.scale_factor:.2f}x")

        # 重绘 ROI 矩形（如果有）
        self._redraw_roi_rect()

    def _display_image(self):
        """将当前图像（按当前缩放比）渲染到 Canvas"""
        self._render_frame(self.original_img)

    def _redisplay_current(self):
        """按当前缩放比重新渲染当前画面（普通图像或实时预览帧）"""
        if self._live_running and self._live_frame_bgr is not None:
            self._display_live_frame(self._live_frame_bgr)
        else:
            self._display_image()

    def _redraw_roi_rect(self):
        """缩放后重新绘制 ROI 矩形"""
        if self.roi_start is None or self.roi_end is None:
            return
        x1, y1 = self.roi_start
        x2, y2 = self.roi_end
        # 映射到缩放后的画布坐标
        x_off, y_off = self._img_offset
        cx1 = x1 * self.scale_factor + x_off
        cy1 = y1 * self.scale_factor + y_off
        cx2 = x2 * self.scale_factor + x_off
        cy2 = y2 * self.scale_factor + y_off
        rx1, rx2 = min(cx1, cx2), max(cx1, cx2)
        ry1, ry2 = min(cy1, cy2), max(cy1, cy2)

        if self.roi_rect_id:
            self.canvas.delete(self.roi_rect_id)
        self.roi_rect_id = self.canvas.create_rectangle(
            rx1, ry1, rx2, ry2,
            outline="#3b82f6", width=2, dash=(4, 2)
        )

    def _get_roi_rect(self):
        """从 roi_info_vars 读取 ROI 矩形。

        Returns:
            (x, y, w, h) 元组；未框选 / 解析失败 / 尺寸<1 时返回 None。
        """
        try:
            x = int(self.roi_info_vars["start_x"].get())
            y = int(self.roi_info_vars["start_y"].get())
            w = int(self.roi_info_vars["width"].get())
            h = int(self.roi_info_vars["height"].get())
        except ValueError:
            return None
        if w < 1 or h < 1:
            return None
        return (x, y, w, h)

    @staticmethod
    def _parse_roi_ini(ini_path, section_name):
        """解析 roi.ini，返回指定 section（文件名）的记录 dict；不存在返回 None。"""
        if not os.path.isfile(ini_path):
            return None
        target = f"[{section_name}]"
        rec = {}
        in_section = False
        try:
            with open(ini_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    if line.startswith("[") and line.endswith("]"):
                        in_section = (line == target)
                        continue
                    if in_section and "=" in line:
                        k, _, v = line.partition("=")
                        rec[k.strip()] = v.strip()
        except Exception:
            return None
        if all(k in rec for k in ("x", "y", "width", "height")):
            return rec
        return None

    def _load_roi_record(self, template_path):
        """按模板文件名在本地 roi.ini 中查找坐标记录，用于加载模板时核对坐标。

        搜索顺序：模板所在目录的 roi.ini → 项目 image/roi.ini。
        Returns: dict(x, y, width, height, source, time) 或 None。
        """
        fname = os.path.basename(template_path)
        cands = [
            os.path.join(os.path.dirname(os.path.abspath(template_path)), "roi.ini"),
            os.path.join(BASE_DIR, "image", "roi.ini"),
        ]
        for ini in cands:
            rec = self._parse_roi_ini(ini, fname)
            if rec:
                return rec
        return None

    def save_roi(self):
        """Save ROI and append coordinates to roi.ini"""
        if self.original_img is None:
            messagebox.showwarning("Warning", "Load an image first")
            return

        rect = self._get_roi_rect()
        if rect is None:
            messagebox.showwarning("Warning", "Select an ROI region first")
            return
        x, y, w, h = rect

        roi = self.original_img[y:y+h, x:x+w]
        if roi.size == 0:
            messagebox.showerror("Error", "Invalid ROI region")
            return

        # Default filename
        default_name = "roi_crop"
        if self.current_path:
            base, ext = os.path.splitext(os.path.basename(self.current_path))
            default_name = f"{base}_roi{ext}"

        save_path = filedialog.asksaveasfilename(
            title="Save ROI",
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[
                ("PNG", "*.png"),
                ("JPEG", "*.jpg"),
                ("BMP", "*.bmp"),
                ("All files", "*.*")
            ]
        )
        if not save_path:
            return

        success = cv2.imwrite(save_path, roi)

        # Append to centralized roi.ini (in the same folder as the saved image)
        roidir = os.path.dirname(save_path)
        ini_path = os.path.join(roidir, "roi.ini")
        base_src = os.path.basename(self.current_path) if self.current_path else "unknown"
        base_saved = os.path.basename(save_path)
        try:
            with open(ini_path, "a", encoding="utf-8") as f:
                f.write(f"\n[{base_saved}]\n")
                f.write(f"source={base_src}\n")
                f.write(f"x={x}\n")
                f.write(f"y={y}\n")
                f.write(f"width={w}\n")
                f.write(f"height={h}\n")
                from datetime import datetime
                f.write(f"time={datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            coord_ok = True
        except Exception:
            coord_ok = False

        if success:
            msg = f"Image saved to:\n{save_path}\n"
            if coord_ok:
                msg += f"Coordinates appended to:\n{ini_path}"
            messagebox.showinfo("Success", msg)
        else:
            messagebox.showerror("Error", "Save failed, check path and permissions")

    def reset(self):
        """重置 ROI 选择"""
        self.roi_start = None
        self.roi_end = None
        self.is_dragging = False
        self._drag_start_canvas = None

        # 清除画布上的矩形
        if self.roi_rect_id:
            self.canvas.delete(self.roi_rect_id)
            self.roi_rect_id = None

        # 重置信息
        self.roi_info_vars["start_x"].set("0")
        self.roi_info_vars["start_y"].set("0")
        self.roi_info_vars["width"].set("0")
        self.roi_info_vars["height"].set("0")

        # 重置预览
        self.preview_canvas.delete("all")
        pw = self.preview_canvas.winfo_width() or 260
        ph = self.preview_canvas.winfo_height() or 200
        self.preview_canvas.create_text(
            pw // 2, ph // 2, text="无预览",
            fill="#666666", font=("Segoe UI", 12), tags="prev_hint", anchor=tk.CENTER
        )

    # ================================================================
    #  相机抓帧功能
    # ================================================================
    # ---------------- 海康 SDK 辅助 ----------------
    def _hik_target_index(self, target):
        """从下拉框项 "Hik#n: 型号 (SN:...)" 解析出海康设备索引；非海康项返回 None"""
        if not isinstance(target, str):
            return None
        m = re.match(r"^Hik#(\d+):", target.strip())
        return int(m.group(1)) if m else None

    def _hik_combo_label(self, dev):
        """把海康设备信息生成为下拉框项文本"""
        return f"Hik#{dev['index']}: {dev['model']} (SN:{dev['serial']})"

    def _source_desc_for_target(self, target):
        """生成状态栏/标题中的取流来源描述"""
        if self._hik_target_index(target) is not None:
            return target
        t = str(target).strip()
        if t.isdigit():
            return f"index {target}"
        return f'"{target}"'

    def _scan_hik_devices(self):
        """尝试用海康 SDK 枚举设备并更新下拉框；有设备返回 True"""
        try:
            devs = hik_camera.list_devices()
        except Exception:
            devs = []
        if not devs:
            return False
        labels = [self._hik_combo_label(d) for d in devs]
        self.camera_idx_combo["values"] = labels
        self.camera_idx_var.set(labels[0])
        names = "; ".join(d["desc"] for d in devs)
        self.camera_status_var.set(
            f"🔍 海康 SDK: 找到 {len(devs)} 台设备\n{names}"
        )
        self.camera_status_label.config(foreground="#059669")
        return True

    def _parse_resolution(self):
        """解析分辨率设置字符串。

        Returns:
            (width, height) 元组；若为默认（空 / Camera Default / auto）返回 None。
            无法解析时也返回 None（由调用方提示）。
        """
        text = self.camera_res_var.get().strip().lower()
        if not text or text in ("camera default", "default", "auto"):
            return None
        # 归一化分隔符：× → x，去除空格
        text = text.replace(" ", "").replace("×", "x")
        if "x" in text:
            parts = text.split("x")
            if len(parts) == 2:
                try:
                    w, h = int(parts[0]), int(parts[1])
                except ValueError:
                    return None
                if 0 < w <= 7680 and 0 < h <= 4320:
                    return (w, h)
        return None

    def _list_camera_devices(self):
        """枚举 DirectShow 视频捕获设备名。

        使用 pygrabber（依赖 comtypes）。注意：32 位注册的滤镜
        （如海康 GigE 相机）只有 32 位进程能枚举到，因此网口相机
        需在 32 位 Python 环境运行本程序。失败时返回空列表。
        """
        try:
            from pygrabber.dshow_graph import FilterGraph
            graph = FilterGraph()
            return list(graph.get_input_devices())
        except Exception:
            return []

    def _scan_devices(self):
        """扫描相机：优先海康 SDK 设备，其次回退 DirectShow 设备名"""
        if self._scan_hik_devices():
            return

        bits = struct.calcsize("P") * 8
        devices = self._list_camera_devices()
        if devices:
            self.camera_idx_combo["values"] = [str(i) for i in range(10)] + devices
            self.camera_idx_var.set(devices[0])
            msg = f"🔍 Found {len(devices)} device(s): " + "; ".join(devices)
            if bits == 64:
                msg += ("\n⚠ 64 位环境看不到 32 位注册的网口/工业相机（如海康 GigE），"
                        "请用 venv32 运行。")
                fg = "#d97706"
            else:
                fg = "#059669"
            self.camera_status_var.set(msg)
            self.camera_status_label.config(foreground=fg)
        else:
            if bits == 64:
                self.camera_status_var.set(
                    "🔍 未枚举到设备。当前是 64 位环境，32 位注册的网口/工业相机"
                    "（如海康 GigE）无法枚举。\n"
                    "请用 32 位环境运行：venv32\\Scripts\\python.exe main.py"
                )
            else:
                self.camera_status_var.set(
                    "🔍 未找到任何 DirectShow 设备。\n"
                    "请确认相机已连接、未被其他程序占用，或已安装厂商滤镜。"
                )
            self.camera_status_label.config(foreground="#dc2626")

    def _open_camera(self, target):
        """打开相机，支持：

        - 海康 SDK 设备（下拉框项 "Hik#n: ..."）：用 MvCameraControl 打开，
          支持 GigE/USB3 工业相机，无需 DirectShow 滤镜。
        - 索引：opencv 后端回退（DSHOW/MSMF/ANY）—— opencv-python wheel 的
          ffmpeg 后端无 libavdevice，Windows 上无法直接打开相机。
        - DirectShow 设备名(str)：先映射到 DirectShow 枚举索引（pygrabber），
          再用 opencv 按索引打开。opencv-python 的 DSHOW 后端不支持按名称打开
          （"can't be used to capture by name"），但 32 位环境下按索引可正常
          打开，包括 32 位注册的网口/工业相机滤镜。
        """
        # 1) 海康 SDK 优先
        hik_idx = self._hik_target_index(target)
        if hik_idx is not None and hik_camera.hik_sdk_available():
            cam = hik_camera.HikCamera(hik_idx)
            if cam.open():
                return cam
            cam.release()

        # 2) OpenCV 回退
        if isinstance(target, str) and not target.isdigit():
            # 设备名 → 映射到枚举索引 → opencv 按索引打开
            try:
                from pygrabber.dshow_graph import FilterGraph
                graph = FilterGraph()
                devices = list(graph.get_input_devices())
                if target in devices:
                    idx = devices.index(target)
                    for b in ("CAP_DSHOW", "CAP_MSMF", "CAP_ANY"):
                        if not hasattr(cv2, b):
                            continue
                        try:
                            cap = cv2.VideoCapture(idx, getattr(cv2, b))
                            if cap.isOpened():
                                return cap
                            cap.release()
                        except Exception:
                            continue
            except Exception:
                pass
            return cv2.VideoCapture()  # 失败时返回未打开的空句柄

        idx = int(target)
        backends = []
        for name in ("CAP_DSHOW", "CAP_MSMF", "CAP_ANY"):
            if hasattr(cv2, name):
                backends.append(getattr(cv2, name))
        for b in backends:
            try:
                cap = cv2.VideoCapture(idx, b)
            except Exception:
                continue
            if cap.isOpened():
                return cap
            cap.release()
        return cv2.VideoCapture(idx)

    # ================================================================
    #  实时取流（VideoCapture 连续帧）
    # ================================================================
    def start_preview(self):
        """启动实时取流：用 VideoCapture 打开相机并循环读取显示画面"""
        target = self.camera_idx_var.get().strip()
        if not target:
            messagebox.showwarning("Warning", "Please enter a camera index or device name")
            return
        source_desc = self._source_desc_for_target(target)

        # 若已在取流，先停止旧的再重新打开
        self.stop_preview()

        self.root.config(cursor="watch")
        self.root.update_idletasks()
        try:
            cap = self._open_camera(target)
            if not cap.isOpened():
                messagebox.showerror(
                    "Camera Error",
                    f"Cannot open camera {source_desc}.\n\n"
                    "Check that the device is connected and not in use by another program."
                )
                return

            # 应用分辨率设置
            res = self._parse_resolution()
            if res is not None:
                req_w, req_h = res
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, req_w)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, req_h)

            self._live_cap = cap
            self._live_running = True
            self._live_source_desc = source_desc
            self._live_warmup = 0
            self._live_last_frame_time = time.time()
            self._live_black_warned = False
            self._live_queue = queue.Queue(maxsize=2)
            self._live_stop = threading.Event()
            self._live_thread = threading.Thread(
                target=self._reader_loop, args=(cap,), daemon=True)
            self._live_thread.start()

            self.camera_preview_btn.config(text="⏹ Stop Preview",
                                           command=self.stop_preview)
            self.camera_grab_btn.config(state=tk.NORMAL)
            self.camera_rec_btn.config(state=tk.NORMAL)
            self.camera_rec_info_var.set("录像：未开始（点击 ⏺ Record Video）")
            self.camera_status_var.set(f"▶ Streaming from camera {source_desc}…")
            self.camera_status_label.config(foreground="#059669")

            self._preview_tick()
        finally:
            self.root.config(cursor="")

    def _reader_loop(self, cap):
        """后台线程：持续读帧并只保留最新一帧到队列，避免 UI 线程阻塞。"""
        while not self._live_stop.is_set():
            try:
                ok, frame = cap.read()
            except Exception:
                ok, frame = False, None
            if ok and frame is not None:
                # 只保留最新帧：先清空再放入，避免 UI 积压
                try:
                    self._live_queue.get_nowait()
                except (queue.Empty, AttributeError):
                    pass
                try:
                    self._live_queue.put_nowait(frame)
                except (queue.Full, AttributeError):
                    pass
            else:
                # 读失败：短暂等待避免忙等（read 本身已带超时）
                time.sleep(0.02)

    def _preview_tick(self):
        """从队列取最新帧并绘制到画布，再安排下一帧（目标 ~30fps，动态调度）"""
        if not self._live_running or self._live_queue is None:
            return
        tick_start = time.time()

        frame = None
        try:
            frame = self._live_queue.get_nowait()
        except (queue.Empty, AttributeError):
            frame = None

        if frame is not None:
            self._live_last_frame_time = time.time()
            # 预热：丢弃开头若干帧（DirectShow/GigE 首帧常黑屏或未就绪）
            if self._live_warmup < 10:
                self._live_warmup += 1
            else:
                self._display_live_frame(frame)
                self._check_live_black(frame)
                # 录像中 → 写入当前帧
                if self._rec_writer is not None:
                    wf = frame
                    if len(wf.shape) == 2:  # 灰度帧需转 BGR 才能写入
                        wf = cv2.cvtColor(wf, cv2.COLOR_GRAY2BGR)
                    self._rec_writer.write(wf)
                    self._rec_frames += 1
                    self._update_rec_status()
        else:
            # 超过 1.5s 未收到帧才提示（避免相机帧率低于 UI 刷新率的瞬时误报）
            if time.time() - self._live_last_frame_time > 1.5:
                self.camera_status_var.set(
                    "⚠ 无法从相机读取帧。请检查连接，"
                    "或确认相机未被其他程序（如 MVS）占用。"
                )
                self.camera_status_label.config(foreground="#dc2626")

        # 动态调度：间隔 = 目标帧间隔 − 本帧处理耗时，避免固定间隔空转
        elapsed_ms = int((time.time() - tick_start) * 1000)
        delay = max(self.PREVIEW_MIN_DELAY_MS, self.PREVIEW_TARGET_MS - elapsed_ms)
        self._live_after_id = self.root.after(delay, self._preview_tick)

    def _display_live_frame(self, frame):
        """将实时帧按当前缩放比绘制到主画布（可通过滚轮/按钮缩放）"""
        if frame is None:
            return
        # frame 已是独立副本（HikCamera.read / cv2.read 均返回新数组），无需再 copy
        self._live_frame_bgr = frame
        h, w = frame.shape[:2]
        self._live_frame_size = (w, h)
        title = f"OpenCV ROI Tool - Live Camera {self._live_source_desc} ({w}x{h})"
        if self.root.title() != title:
            self.root.title(title)
        self._render_frame(frame)

    def _check_live_black(self, frame):
        """检测实时帧是否全黑（GigE 相机采集/触发模式非连续时常见）。

        全黑时在状态栏提示用户去海康 MVS 检查：采集模式=连续、
        触发模式=关(Free-Run)、自动曝光开启，然后注销相机再试；
        画面恢复后状态栏自动复位。调用方需保证先调用 _display_live_frame。
        """
        try:
            brightness = float(frame.mean())
        except Exception:
            return
        if brightness < 5.0:
            if not self._live_black_warned:
                self._live_black_warned = True
                self.camera_status_var.set(
                    f"⚠ 实时画面全黑 (mean={brightness:.0f})\n"
                    "海康 MVS 中请确认：采集模式=连续、触发模式=关(Free-Run)、\n"
                    "自动曝光开启，然后注销相机再试。"
                )
                self.camera_status_label.config(foreground="#dc2626")
            self.root.title(
                f"OpenCV ROI Tool - Live Camera {self._live_source_desc} (⚠ BLACK)"
            )
        elif self._live_black_warned:
            # 恢复出图 → 复位警告并提示恢复正常
            self._live_black_warned = False
            self.camera_status_var.set(
                f"▶ Streaming from camera {self._live_source_desc}…（已恢复出图）"
            )
            self.camera_status_label.config(foreground="#059669")

    def _grab_live_frame(self):
        """从正在进行的取流中抓取当前显示帧，进入正常处理流程"""
        if not self._live_running or self._live_frame_bgr is None:
            return
        frame = self._live_frame_bgr
        if frame is None or frame.size == 0:
            messagebox.showerror("Camera Error", "Failed to read a frame from live stream.")
            return

        self.original_img = frame
        self.backup_img = frame.copy()
        self.current_path = None
        # 保留当前缩放级别：用户在预览时可能已缩小/放大，Snapshot 不应重置为 1:1

        # 自动保存快照到 SNAPSHOT_DIR（毫秒时间戳，避免同秒覆盖，BMP 无损格式）
        snap_path = None
        try:
            os.makedirs(SNAPSHOT_DIR, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            ms = int(time.time() * 1000) % 1000
            snap_path = os.path.join(SNAPSHOT_DIR, f"snapshot_{ts}_{ms:03d}.bmp")
            cv2.imwrite(snap_path, frame)
        except Exception:
            snap_path = None

        self.reset()
        self.clear_match()
        self._display_image()

        h, w = frame.shape[:2]
        self.root.title(f"OpenCV ROI Tool - Camera {self._live_source_desc} ({w}x{h})")
        if snap_path:
            self.camera_status_var.set(
                f"⏺ 已抓帧并保存 → {snap_path} ({w}x{h})。\n"
                "Click ⏹ Stop Preview when done."
            )
        else:
            self.camera_status_var.set(
                f"⏺ Grabbed frame from live stream ({w}x{h}). "
                "Click ⏹ Stop Preview when done."
            )
        self.camera_status_label.config(foreground="#3b82f6")

    # ----------------------------------------------------------------
    #  录像（VideoWriter）
    # ----------------------------------------------------------------
    def _toggle_recording(self):
        """录像开关：未录 → 开始；录制中 → 停止"""
        if self._rec_running:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self):
        """基于当前实时帧开始录制视频，保存到 recordings/ 目录"""
        if not self._live_running or self._live_cap is None:
            return
        if self._live_frame_size is None:
            messagebox.showwarning(
                "Warning", "暂无画面帧。请先启动 ▶ Start Preview。"
            )
            return
        w, h = self._live_frame_size

        # 帧率：优先用相机上报值，取不到则按预览 tick（约 30fps）
        fps = 30.0
        try:
            p = self._live_cap.get(cv2.CAP_PROP_FPS)
            if p and p > 1.0:
                fps = float(p)
        except Exception:
            pass

        os.makedirs(RECORDING_DIR, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        ms = int(time.time() * 1000) % 1000

        # 优先 mp4v/mp4，失败回退 MJPG/avi
        writer = None
        path = None
        for codec_str, ext in (("mp4v", "mp4"), ("MJPG", "avi")):
            fourcc = cv2.VideoWriter_fourcc(*codec_str)
            p = os.path.join(RECORDING_DIR, f"cam_{ts}_{ms:03d}.{ext}")
            w_ = cv2.VideoWriter(p, fourcc, fps, (w, h))
            if w_.isOpened():
                writer, path = w_, p
                break
            w_.release()
        if writer is None:
            messagebox.showerror(
                "Record Error", "无法创建录像文件（编码器不可用）。"
            )
            return

        self._rec_writer = writer
        self._rec_running = True
        self._rec_path = path
        self._rec_frames = 0
        self._rec_fps = fps
        self._rec_start_time = time.time()

        self.camera_rec_btn.config(text="⏹ Stop Recording")
        self.camera_rec_info_var.set("● 录像中…")
        self.camera_status_var.set(f"● 正在录像 → {path}")
        self.camera_status_label.config(foreground="#dc2626")

    def _stop_recording(self, quiet=False):
        """停止录像并保存文件。quiet=True 时不弹提示（如停止预览时自动保存）"""
        if self._rec_writer is None:
            return
        try:
            self._rec_writer.release()
        except Exception:
            pass
        self._rec_writer = None
        self._rec_running = False
        self.camera_rec_btn.config(text="⏺ Record Video")
        if quiet:
            return
        dur = time.time() - self._rec_start_time
        self.camera_rec_info_var.set(
            f"已保存 {os.path.basename(self._rec_path)} · {dur:.1f}s"
        )
        self.camera_status_var.set(
            f"⏹ 录像已保存：{self._rec_path}（{self._rec_frames} 帧，{dur:.1f}s）"
        )
        self.camera_status_label.config(foreground="#3b82f6")

    def _update_rec_status(self):
        """更新录像状态标签（时长 + 帧数）"""
        if self._rec_writer is None:
            return
        elapsed = time.time() - self._rec_start_time
        self.camera_rec_info_var.set(
            f"● 录像中 {int(elapsed)}s · {self._rec_frames} 帧"
        )

    def stop_preview(self):
        """停止实时取流并释放相机"""
        self._live_running = False
        if self._live_after_id is not None:
            try:
                self.root.after_cancel(self._live_after_id)
            except Exception:
                pass
            self._live_after_id = None
        # 停止后台读线程并等待退出（read 最多阻塞 ~500ms）
        if self._live_stop is not None:
            self._live_stop.set()
        if self._live_thread is not None and self._live_thread.is_alive():
            try:
                self._live_thread.join(timeout=1.0)
            except Exception:
                pass
        self._live_thread = None
        self._live_stop = None
        # 清空帧队列
        if self._live_queue is not None:
            try:
                while True:
                    self._live_queue.get_nowait()
            except (queue.Empty, AttributeError):
                pass
            self._live_queue = None
        if self._live_cap is not None:
            try:
                self._live_cap.release()
            except Exception:
                pass
            self._live_cap = None
        self._live_frame_bgr = None

        self.camera_preview_btn.config(text="▶ Start Preview",
                                       command=self.start_preview)
        self.camera_grab_btn.config(state=tk.DISABLED)
        self.camera_rec_btn.config(state=tk.DISABLED)
        self.camera_rec_info_var.set("录像：未开始")
        self._stop_recording(quiet=True)  # 停止预览时若在录，自动保存
        self.camera_status_var.set(
            "⏹ Preview stopped. Select a camera and click ▶ Start Preview."
        )
        self.camera_status_label.config(foreground="#64748b")

    def _on_close(self):
        """窗口关闭时释放取流资源"""
        self.stop_preview()
        hik_camera.hik_finalize()
        self.root.destroy()

    # ================================================================
    #  二值化功能
    # ================================================================
    def _on_threshold_change(self, value):
        """Update threshold label when slider moves"""
        self.threshold_label.config(text=str(int(float(value))))

    def _threshold_decrease(self):
        """Decrease threshold by 1"""
        new_val = max(0, self.threshold_var.get() - 1)
        self.threshold_var.set(new_val)
        self.threshold_label.config(text=str(new_val))

    def _threshold_increase(self):
        """Increase threshold by 1"""
        new_val = min(255, self.threshold_var.get() + 1)
        self.threshold_var.set(new_val)
        self.threshold_label.config(text=str(new_val))

    def binarize_image(self):
        """对原图进行二值化，直接在主窗口显示"""
        if self.original_img is None:
            messagebox.showwarning("Warning", "Load an image first")
            return

        # Ensure backup exists
        if self.backup_img is None:
            self.backup_img = self.original_img.copy()

        # 每次都从备份原图重新处理，滑动阈值后重新点击也能生效
        img = self.backup_img.copy()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        thresh_val = self.threshold_var.get()
        _, binary = cv2.threshold(gray, thresh_val, 255, cv2.THRESH_BINARY)

        # 将单通道二值图转回 3 通道 BGR 以便统一显示
        self.original_img = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)

        # 刷新显示
        self.reset()
        self._display_image()

        self.root.title(f"OpenCV ROI Tool - Binarized (threshold={thresh_val})")

    def restore_image(self):
        """还原到原始图像"""
        if self.backup_img is None:
            messagebox.showwarning("Warning", "No backup to restore")
            return

        self.original_img = self.backup_img.copy()
        self.reset()
        self._display_image()

        base = os.path.basename(self.current_path) if self.current_path else ""
        h, w = self.original_img.shape[:2]
        self.root.title(f"OpenCV ROI Tool - {base} ({w}x{h})")

    # ================================================================
    #  Template Matching（已拆分至 match_mixin.py 的 MatchMixin）
    # ================================================================
    # ================================================================
    #  OCR（已拆分至 ocr_mixin.py 的 OcrMixin）
    # ================================================================
    # ================================================================
    #  辅助功能
    # ================================================================
    def get_roi_pixels(self):
        """获取 ROI 像素数据 (用于后续扩展: 直方图、滤镜等)"""
        if self.original_img is None:
            return None
        rect = self._get_roi_rect()
        if rect is None:
            return None
        x, y, w, h = rect
        return self.original_img[y:y+h, x:x+w].copy()


# ================================================================
#  程序入口
# ================================================================
if __name__ == "__main__":
    root = tk.Tk()
    app = ROITool(root)
    root.protocol("WM_DELETE_WINDOW", app._on_close)
    root.mainloop()
