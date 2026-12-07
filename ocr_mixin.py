# -*- coding: utf-8 -*-
"""OCR 逻辑（Mixin，混入 ROITool 使用）

从 main.py 拆出，降低主文件体积。依赖宿主对象（ROITool）提供：
ocr_preprocess_var / ocr_lang_var / ocr_result_text / ocr_status_var /
original_img / _get_roi_rect() 等。
"""
import os
import subprocess

import cv2
import pytesseract
import tkinter as tk
from tkinter import messagebox


class OcrMixin:
    # ================================================================
    #  OCR Functions
    # ================================================================
    def _find_tesseract(self):
        """Find Tesseract-OCR installation path"""
        self._tesseract_ok = False
        # Common installation paths
        candidates = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
            os.path.expandvars(r"%USERPROFILE%\AppData\Local\Tesseract-OCR\tesseract.exe"),
        ]
        for p in candidates:
            if os.path.isfile(p):
                pytesseract.pytesseract.tesseract_cmd = p
                self._tesseract_ok = True
                self._tesseract_path = p
                return

        # Try from PATH
        try:
            result = subprocess.run(["tesseract", "--version"], capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                self._tesseract_ok = True
                self._tesseract_path = "tesseract (from PATH)"
                return
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        self._tesseract_path = None

    def _ocr_preprocess(self, img):
        """Apply preprocessing to image before OCR"""
        proc = self.ocr_preprocess_var.get()
        if proc == "None":
            return img
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if proc == "Grayscale":
            return gray
        elif proc == "Threshold":
            _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            return binary
        elif proc == "Invert":
            _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
            return binary
        elif proc == "Thresh+Invert":
            _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            return cv2.bitwise_not(binary)
        return img

    def _ocr_run(self, img_cv, source_label):
        """Run OCR on an OpenCV image and display result"""
        if not self._tesseract_ok:
            messagebox.showerror("OCR Error",
                "Tesseract OCR is not installed.\n\n"
                "Install from: https://github.com/tesseract-ocr/tesseract\n"
                "Or run in terminal: winget install tesseract-ocr.tesseract")
            return

        try:
            processed = img_cv.copy()

            # Auto-scale small images for better OCR
            h, w = processed.shape[:2]
            scale = 1.0
            if w < 100 or h < 100:
                scale = max(2.0, 200.0 / min(w, h))
                new_w = int(w * scale)
                new_h = int(h * scale)
                processed = cv2.resize(processed, (new_w, new_h), interpolation=cv2.INTER_CUBIC)

            # Auto preprocess: convert to grayscale + adaptive threshold
            gray = cv2.cvtColor(processed, cv2.COLOR_BGR2GRAY)
            # Apply the user's chosen preprocessing
            proc = self.ocr_preprocess_var.get()
            if proc == "None" or proc == "Grayscale":
                # Default: use adaptive threshold for better results
                binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                               cv2.THRESH_BINARY, 31, 2)
                processed = binary
            elif proc == "Threshold":
                _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
                processed = binary
            elif proc == "Invert":
                _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
                processed = binary
            elif proc == "Thresh+Invert":
                _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
                processed = cv2.bitwise_not(binary)

            # Run OCR - use PSM 7 for ROI (single text line), PSM 3 for full image
            lang = self.ocr_lang_var.get()
            psm = "7" if source_label == "ROI" else "3"
            config = f"--psm {psm} --oem 3"
            # 一次 image_to_data 同时取文本与置信度（避免 tesseract 跑两遍）
            data = pytesseract.image_to_data(
                processed, lang=lang, config=config,
                output_type=pytesseract.Output.DICT)
            # 按行重组文本（保留换行结构）
            text_parts = []
            prev_key = None
            for i in range(len(data.get("text", []))):
                conf = data["conf"][i]
                word = str(data["text"][i])
                if conf == "-1" or not word.strip():
                    continue
                key = (data["block_num"][i], data["par_num"][i],
                       data["line_num"][i])
                if prev_key is not None and key != prev_key:
                    text_parts.append("\n")
                elif text_parts and not text_parts[-1].endswith("\n"):
                    text_parts.append(" ")
                text_parts.append(word)
                prev_key = key
            text = "".join(text_parts).strip()
            confs = [c for c in data["conf"] if c != "-1"]
            avg_conf = sum(float(c) for c in confs) / len(confs) if confs else 0.0

            # Display result
            self.ocr_result_text.config(state=tk.NORMAL)
            self.ocr_result_text.delete("1.0", tk.END)

            info = f"── {source_label} | lang={lang} | conf={avg_conf:.0f}% | {h}×{w}px"
            if scale > 1.0:
                info += f" | scaled x{scale:.0f}"
            info += f" ──\n"
            self.ocr_result_text.insert("1.0", info)

            if text.strip():
                self.ocr_result_text.insert("2.0", text.strip())
            else:
                self.ocr_result_text.insert("2.0", "(No text detected)")

            self.ocr_result_text.config(state=tk.DISABLED)
            self.ocr_status_var.set(f"OK ({source_label})")

        except pytesseract.TesseractError as e:
            messagebox.showerror("OCR Error", f"Tesseract error:\n{e}")
        except Exception as e:
            messagebox.showerror("OCR Error", f"Unexpected error:\n{e}")

    def ocr_on_roi(self):
        """Run OCR on the selected ROI region"""
        if self.original_img is None:
            messagebox.showwarning("Warning", "Load an image first")
            return

        rect = self._get_roi_rect()
        if rect is None:
            messagebox.showwarning("Warning", "Select an ROI region first")
            return
        x, y, w, h = rect

        if w < 4 or h < 4:
            messagebox.showwarning("Warning", "ROI region too small for OCR")
            return

        roi = self.original_img[y:y+h, x:x+w].copy()
        self._ocr_run(roi, "ROI")

    def ocr_full_image(self):
        """Run OCR on the full image"""
        if self.original_img is None:
            messagebox.showwarning("Warning", "Load an image first")
            return

        self._ocr_run(self.original_img.copy(), "Full Image")

    def _ocr_copy(self):
        """Copy OCR result text to clipboard"""
        text = self.ocr_result_text.get("1.0", tk.END).strip()
        # Remove the info header line if present
        lines = text.split("\n")
        if lines and lines[0].startswith("──"):
            text = "\n".join(lines[1:]).strip()
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.ocr_status_var.set("Copied to clipboard!")
