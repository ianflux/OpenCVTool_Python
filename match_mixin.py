# -*- coding: utf-8 -*-
"""模板匹配逻辑（Mixin，混入 ROITool 使用）

从 main.py 拆出，降低主文件体积。依赖宿主对象（ROITool）提供：
original_img / template_img / template_path / template_canvas /
match_method_var / match_thresh_var / match_thresh_label /
match_result_var / match_result_text / canvas / _match_rect_ids /
_img_offset / scale_factor / _display_image() / _get_roi_rect() 等。
"""
import os

import cv2
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import Image, ImageTk


class MatchMixin:
    # ================================================================
    #  Template Matching
    # ================================================================
    def _on_match_thresh_change(self, value):
        """Update threshold label when slider moves"""
        self.match_thresh_label.config(text=f"{float(value):.2f}")

    def _match_thresh_decrease(self):
        """Decrease match threshold by 0.01"""
        new_val = max(0.0, round(self.match_thresh_var.get() - 0.01, 2))
        self.match_thresh_var.set(new_val)
        self.match_thresh_label.config(text=f"{new_val:.2f}")

    def _match_thresh_increase(self):
        """Increase match threshold by 0.01"""
        new_val = min(1.0, round(self.match_thresh_var.get() + 0.01, 2))
        self.match_thresh_var.set(new_val)
        self.match_thresh_label.config(text=f"{new_val:.2f}")

    def _show_template_preview(self):
        """Show template preview in the UI"""
        self.template_canvas.delete("all")
        if self.template_img is None:
            self.template_canvas.create_text(
                120, 40, text="No template", fill="#666666",
                font=("Segoe UI", 10), tags="tpl_hint", anchor=tk.CENTER
            )
            return

        # BGR -> RGB
        rgb = cv2.cvtColor(self.template_img, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)

        # Scale preview
        cw = self.template_canvas.winfo_width() or 240
        ch = 80
        pil_img.thumbnail((cw, ch), Image.LANCZOS)
        tk_img = ImageTk.PhotoImage(pil_img)

        # Center display
        iw, ih = pil_img.size
        self.template_canvas.create_image(
            max(0, (cw - iw) // 2), max(0, (ch - ih) // 2),
            image=tk_img, anchor=tk.NW
        )
        self.template_canvas.image = tk_img  # keep reference

        # Show size info
        th, tw = self.template_img.shape[:2]
        self.template_canvas.create_text(
            cw - 5, 5, text=f"{tw}×{th}",
            fill="#3b82f6", font=("Segoe UI", 9), anchor=tk.NE
        )

    def roi_to_template(self):
        """将当前 ROI 设置为模板"""
        if self.original_img is None:
            messagebox.showwarning("Warning", "Load an image first")
            return

        rect = self._get_roi_rect()
        if rect is None:
            messagebox.showwarning("Warning", "Select an ROI region first")
            return
        x, y, w, h = rect

        if w < 2 or h < 2:
            messagebox.showwarning("Warning", "ROI region too small, select a larger area")
            return

        self.template_img = self.original_img[y:y+h, x:x+w].copy()
        self.template_path = "ROI selection"
        self.template_coords = None   # ROI 模板无本地坐标记录
        self._show_template_preview()
        self.clear_match()
        self._set_match_result(f"Template: {w}×{h}")

    def load_template(self):
        """Load an external image as template"""
        path = filedialog.askopenfilename(
            title="Select Template Image",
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

        self.template_img = img
        self.template_path = os.path.basename(path)
        self._show_template_preview()
        th, tw = img.shape[:2]
        self.clear_match()  # 先清除上一轮匹配结果，避免覆盖下方信息

        # 核对本地 roi.ini 中保存的坐标（尺寸核对，并记录为位置核对基准）
        rec = self._load_roi_record(path)
        self.template_coords = rec
        if rec:
            rw, rh = int(rec["width"]), int(rec["height"])
            msg = (f"Template: {tw}×{th} | 已核对坐标 "
                   f"x={rec['x']} y={rec['y']} w={rw} h={rh} "
                   f"(源 {rec.get('source', '?')})")
            if (rw, rh) != (tw, th):
                msg += f" ⚠ 尺寸与记录不符({rw}×{rh})"
        else:
            msg = f"Template: {tw}×{th} | 未在 roi.ini 中找到坐标记录"
        self._set_match_result(msg)

    # ================================================================
    #  Match result display helper
    # ================================================================
    def _set_match_result(self, text):
        """Update match result variable and the Text display widget"""
        self.match_result_var.set(text)
        if hasattr(self, 'match_result_text'):
            self.match_result_text.config(state=tk.NORMAL)
            self.match_result_text.delete("1.0", tk.END)
            self.match_result_text.insert("1.0", text)
            self.match_result_text.config(state=tk.DISABLED)

    def match_template(self):
        """Run template matching and draw results on the canvas"""
        if self.original_img is None:
            messagebox.showwarning("Warning", "Load an image first")
            return
        if self.template_img is None:
            messagebox.showwarning("Warning", "Set a template first (from ROI or load)")
            return

        tpl_h, tpl_w = self.template_img.shape[:2]
        if tpl_h > self.original_img.shape[0] or tpl_w > self.original_img.shape[1]:
            messagebox.showerror("Error", "Template is larger than the current image")
            return

        # Select matching method
        method_map = {
            "TM_CCOEFF_NORMED": cv2.TM_CCOEFF_NORMED,
            "TM_CCORR_NORMED": cv2.TM_CCORR_NORMED,
            "TM_SQDIFF_NORMED": cv2.TM_SQDIFF_NORMED,
        }
        method_name = self.match_method_var.get()
        method = method_map.get(method_name, cv2.TM_CCOEFF_NORMED)
        threshold = self.match_thresh_var.get()

        # Run template matching on the current display image
        match_img = self.original_img.copy()
        result = cv2.matchTemplate(match_img, self.template_img, method)
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

        # Determine best match based on method
        if method in (cv2.TM_SQDIFF_NORMED, cv2.TM_SQDIFF):
            # Lower value = better match
            best_val = min_val
            best_loc = min_loc
            found = result <= threshold
        else:
            # Higher value = better match
            best_val = max_val
            best_loc = max_loc
            found = result >= threshold

        # Collect all matching positions
        locations = np.where(found)
        match_points = list(zip(*locations[::-1]))  # list of (x, y)

        # De-duplicate: merge overlapping rectangles
        rects = [(pt[0], pt[1], pt[0] + tpl_w, pt[1] + tpl_h)
                 for pt in match_points]
        if not rects:
            self._set_match_result(f"No match (best={best_val:.3f}, thresh={threshold:.2f})")
            return

        # 快速 NMS：按模板尺寸分桶 + 并查集合并重叠矩形（近线性，替代 O(n²)）
        n = len(rects)
        parent = list(range(n))

        def _find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def _union(a, b):
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra

        buckets = {}
        for i, (x1, y1, _x2, _y2) in enumerate(rects):
            key = (x1 // max(1, tpl_w), y1 // max(1, tpl_h))
            buckets.setdefault(key, []).append(i)

        for (bx, by), ids in buckets.items():
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    other = buckets.get((bx + dx, by + dy))
                    if not other:
                        continue
                    for a in ids:
                        for b in other:
                            if a >= b:
                                continue
                            r1, r2 = rects[a], rects[b]
                            ox = min(r1[2], r2[2]) - max(r1[0], r2[0])
                            oy = min(r1[3], r2[3]) - max(r1[1], r2[1])
                            if ox > tpl_w * 0.3 and oy > tpl_h * 0.3:
                                _union(a, b)

        # 每组求包围盒
        groups_map = {}
        for i in range(n):
            groups_map.setdefault(_find(i), []).append(rects[i])
        merged = []
        for g in groups_map.values():
            xs = [p[0] for p in g] + [p[2] for p in g]
            ys = [p[1] for p in g] + [p[3] for p in g]
            merged.append((min(xs), min(ys), max(xs), max(ys)))

        # Draw results on canvas
        self.clear_match()
        self._display_image()  # redraw clean image

        # Get display offset & scale
        x_off, y_off = self._img_offset

        # ---- 位置核对：按 roi.ini 基准坐标 + 像素容差，区分目标与其它相同图案 ----
        coords = getattr(self, "template_coords", None)
        pos_check = (coords is not None
                     and bool(getattr(self, "match_pos_check_var", None)
                              and self.match_pos_check_var.get()))
        nominal = None
        tol = 0
        offsets = []      # 每个匹配的 (dx, dy, manhattan)
        target_idx = []   # 容差内（目标）索引，按距离升序
        other_idx = []    # 容差外（其它图案）索引
        if pos_check:
            nominal = (int(coords["x"]) + int(coords["width"]) / 2.0,
                       int(coords["y"]) + int(coords["height"]) / 2.0)
            tol = max(0, int(self.match_pos_tol_var.get()))
            for i, (x1, y1, x2, y2) in enumerate(merged):
                cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                dx, dy = cx - nominal[0], cy - nominal[1]
                offsets.append((dx, dy, abs(dx) + abs(dy)))
                if abs(dx) <= tol and abs(dy) <= tol:
                    target_idx.append(i)
                else:
                    other_idx.append(i)
            target_idx.sort(key=lambda i: offsets[i][2])
        else:
            target_idx = list(range(len(merged)))

        # Colors for match results (distinct from ROI blue #3b82f6)
        colors = ["#e74c3c", "#d97706", "#db2777", "#059669", "#8e44ad"]
        for idx, (x1, y1, x2, y2) in enumerate(merged):
            # Map to canvas coordinates
            cx1 = int(x1 * self.scale_factor) + x_off
            cy1 = int(y1 * self.scale_factor) + y_off
            cx2 = int(x2 * self.scale_factor) + x_off
            cy2 = int(y2 * self.scale_factor) + y_off

            if nominal is not None:
                if idx in target_idx:
                    if idx == target_idx[0]:
                        color = "#16a34a"   # 目标（主）
                        tag = f"#{idx+1} 目标"
                        if offsets:
                            dx, dy, _ = offsets[idx]
                            tag += f" ({dx:+.0f},{dy:+.0f})"
                    else:
                        color = "#86efac"   # 目标（次）
                        tag = f"#{idx+1} 目标"
                else:
                    color = "#94a3b8"       # 其它图案
                    tag = f"#{idx+1} 其它"
            else:
                color = colors[idx % len(colors)]
                tag = f"#{idx+1}"

            rect_id = self.canvas.create_rectangle(
                cx1, cy1, cx2, cy2,
                outline=color, width=2
            )
            # Add label
            label_id = self.canvas.create_text(
                cx1, cy1 - 5, text=tag,
                fill=color, font=("Segoe UI", 9, "bold"), anchor=tk.SW
            )
            self._match_rect_ids.extend([rect_id, label_id])

        # Update match info in UI
        short_name = os.path.splitext(os.path.basename(self.template_path))[0] if self.template_path else ""
        info = (f"{len(merged)} match(es) | "
                f"\"{short_name}\" ({tpl_w}×{tpl_h}) | "
                f"{method_name} | "
                f"thresh={threshold:.2f} | "
                f"best={best_val:.3f}")
        if nominal is not None:
            if target_idx:
                dx, dy, _ = offsets[target_idx[0]]
                info += (f"\n目标 {len(target_idx)} / 命中 {len(merged)} | "
                         f"偏差 ({dx:+.0f},{dy:+.0f}) | 容差 ±{tol}px")
                if other_idx:
                    info += f" | 其它图案 {len(other_idx)}"
            else:
                best_i = min(range(len(offsets)), key=lambda i: offsets[i][2])
                dx, dy, _ = offsets[best_i]
                info += (f"\n⚠ 目标未命中 | 最近偏差 ({dx:+.0f},{dy:+.0f}) "
                         f"> 容差 ±{tol}px | 命中 {len(merged)}")
        elif coords:
            info += (f"\n模板原始坐标: x={coords['x']} y={coords['y']} "
                     f"w={coords['width']} h={coords['height']}")
        self._set_match_result(info)

    def clear_match(self):
        """Clear match results from canvas and text display"""
        for rid in self._match_rect_ids:
            self.canvas.delete(rid)
        self._match_rect_ids = []
        self._set_match_result("No match")
