# -*- mode: python ; coding: utf-8 -*-
"""Generate ROI_Tool.ico — OpenCV ROI Tool 应用图标。

设计主题：深色圆角底 + 图片画布 + 高亮绿色 ROI 框选 + 中心十字线
（体现"鼠标框选感兴趣区域"的核心功能）。
"""
import os
from PIL import Image, ImageDraw, ImageFont

OUT_ICO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ROI_Tool.ico")

# 4x 超采样抗锯齿
SS = 4
S = 512 * SS  # 超采样画布尺寸


def lerp(c1, c2, t):
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))


def rounded_gradient(size, top, bottom, radius):
    """垂直渐变圆角矩形。"""
    img = Image.new("RGB", (size, size), bottom)
    d = ImageDraw.Draw(img)
    w = size
    rows = 32
    for i in range(rows):
        t = i / (rows - 1)
        y0 = int(size * i / rows)
        y1 = int(size * (i + 1) / rows) + 1
        d.rectangle([0, y0, w, y1], fill=lerp(top, bottom, t))
    # 圆角遮罩
    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    out = Image.new("RGB", (size, size), (0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def draw_image_content(d, box):
    """在 box (x0,y0,x1,y1) 内绘制一张"照片"（渐变天空+太阳+山+网格），
    代表图像/相机取流。"""
    x0, y0, x1, y1 = box
    # 背景渐变（天空）
    sky = Image.new("RGB", (x1 - x0, y1 - y0), (0, 0, 0))
    sd = ImageDraw.Draw(sky)
    rows = 24
    for i in range(rows):
        t = i / (rows - 1)
        sd.rectangle([0, int((y1 - y0) * i / rows), x1 - x0,
                      int((y1 - y0) * (i + 1) / rows) + 1],
                     fill=lerp((64, 140, 220), (180, 225, 255), t))
    # 太阳
    cx, cy = int((x1 - x0) * 0.72), int((y1 - y0) * 0.32)
    r = int((y1 - y0) * 0.10)
    sd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 214, 110))
    # 山
    sd.polygon([(0, y1 - y0), int((x1 - x0) * 0.30), int((y1 - y0) * 0.55),
                int((x1 - x0) * 0.55), y1 - y0],
               fill=lerp((44, 90, 60), (30, 60, 45), 0.5))
    sd.polygon([int((x1 - x0) * 0.35), y1 - y0,
                int((x1 - x0) * 0.68), int((y1 - y0) * 0.45),
                x1 - x0, y1 - y0],
               fill=(58, 120, 82))
    # 网格（图像像素感）
    g = int((y1 - y0) * 0.11)
    for gx in range(x0, x1, g):
        sd.line([gx - x0, 0, gx - x0, y1 - y0], fill=(255, 255, 255, 60), width=2)
    for gy in range(y0, y1, g):
        sd.line([0, gy - y0, x1 - x0, gy - y0], fill=(255, 255, 255, 60), width=2)
    sky = sky.resize((x1 - x0, y1 - y0))
    return sky


def main():
    bg = rounded_gradient(S, (38, 88, 160), (16, 32, 64), radius=int(96 * SS))
    d = ImageDraw.Draw(bg, "RGBA")

    # ---- 图片画布（带边框的"照片"）----
    pad = int(58 * SS)
    frame = [pad, pad, S - pad, S - pad]
    photo = draw_image_content(d, frame)
    bg.paste(photo, (frame[0], frame[1]))
    d.rectangle(frame, outline=(255, 255, 255, 230), width=int(8 * SS))
    # 画布外白角（相框感）
    d.rounded_rectangle(frame, radius=int(16 * SS), outline=(255, 255, 255, 255),
                        width=int(10 * SS))

    # ---- 绿色 ROI 框选（四角括号 + 中心十字）----
    roi = [int(0.30 * S), int(0.36 * S), int(0.72 * S), int(0.66 * S)]
    green = (46, 224, 110, 255)
    green_dim = (46, 224, 110, 70)
    lw = int(16 * SS)   # 括号线宽
    bl = int(64 * SS)   # 括号边长
    x0, y0, x1, y1 = roi

    # 半透明填充
    d.rectangle(roi, fill=green_dim, outline=None)

    def corner(px, py, dx, dy):
        # 画 L 形括号
        d.line([px, py, px + dx * bl, py], fill=green, width=lw)
        d.line([px, py, px, py + dy * bl], fill=green, width=lw)

    corner(x0, y0, 1, 1)
    corner(x1, y0, -1, 1)
    corner(x0, y1, 1, -1)
    corner(x1, y1, -1, -1)

    # 中心十字（瞄准点）
    cxm = (x0 + x1) // 2
    cym = (y0 + y1) // 2
    cl = int(52 * SS)      # 十字臂长
    cw = int(16 * SS)      # 十字线宽
    d.line([cxm - cl, cym, cxm + cl, cym], fill=green, width=cw)
    d.line([cxm, cym - cl, cxm, cym + cl], fill=green, width=cw)
    # 中心点
    pr = int(26 * SS)
    d.ellipse([cxm - pr, cym - pr, cxm + pr, cym + pr], fill=green, outline=None)

    # 右下角小放大镜（图像/检视感）
    lx, ly, lr = int(0.78 * S), int(0.78 * S), int(72 * SS)
    d.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], outline=(255, 255, 255, 235),
              width=int(14 * SS))
    hlen = int(52 * SS)
    d.line([lx + lr * 0.62, ly + lr * 0.62, lx + lr * 0.62 + hlen, ly + lr * 0.62 + hlen],
           fill=(255, 255, 255, 235), width=int(22 * SS))

    # ---- 缩放 & 保存 ---- 
    img = bg.resize((512, 512), Image.LANCZOS)
    ico = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    ico.paste(img.convert("RGB"), (0, 0))
    # 圆角 alpha 遮罩
    a = Image.new("L", (512, 512), 0)
    ad = ImageDraw.Draw(a)
    ad.rounded_rectangle([0, 0, 511, 511], radius=96, fill=255)
    ico.putalpha(a)

    ico.save(OUT_ICO, format="ICO", sizes=[(16, 16), (24, 24), (32, 32),
                                           (48, 48), (64, 64), (128, 128),
                                           (256, 256)])
    print("OK ->", os.path.abspath(OUT_ICO))


if __name__ == "__main__":
    main()
