#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import os
import re
import sys

try:
    from PIL import Image, ImageOps
except ImportError:
    sys.exit("缺少 Pillow，请先执行：pip install pillow")

try:
    LANCZOS = Image.Resampling.LANCZOS
except AttributeError:  # Pillow < 9.1
    LANCZOS = Image.LANCZOS

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
PAGE_SIZES = {
    "A4": (210, 297),
    "A3": (297, 420),
    "A5": (148, 210),
    "LETTER": (215.9, 279.4),
    "LEGAL": (215.9, 355.6),
}


def natural_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def collect_images(paths, do_sort=True):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for name in os.listdir(p):
                if os.path.splitext(name)[1].lower() in IMAGE_EXTS:
                    files.append(os.path.join(p, name))
        elif os.path.isfile(p):
            files.append(p)          # 显式给出的文件不检查扩展名
        else:
            print(f"{p}", file=sys.stderr)

    if do_sort:
        files.sort(key=lambda f: natural_key(os.path.basename(f)))
    return files


def load_as_rgb(path):
    img = Image.open(path)
    img.load()                                   # 强制读取，避免文件句柄问题

    try:
        img = ImageOps.exif_transpose(img)       # 手机照片方向修正
    except Exception:
        pass

    has_alpha = img.mode in ("RGBA", "LA") or (
        img.mode == "P" and "transparency" in img.info
    )
    if has_alpha:
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def shrink(img, max_side):
    if max_side and max(img.size) > max_side:
        r = max_side / max(img.size)
        img = img.resize((max(1, round(img.width * r)),
                          max(1, round(img.height * r))), LANCZOS)
    return img


def fit_on_page(img, page_size_mm, margin_mm, dpi):
    pw = max(1, round(page_size_mm[0] / 25.4 * dpi))
    ph = max(1, round(page_size_mm[1] / 25.4 * dpi))
    m = max(0, round(margin_mm / 25.4 * dpi))

    canvas = Image.new("RGB", (pw, ph), (255, 255, 255))
    max_w, max_h = max(1, pw - 2 * m), max(1, ph - 2 * m)

    ratio = min(max_w / img.width, max_h / img.height)
    new_w = max(1, round(img.width * ratio))
    new_h = max(1, round(img.height * ratio))

    canvas.paste(img.resize((new_w, new_h), LANCZOS),
                 ((pw - new_w) // 2, (ph - new_h) // 2))
    return canvas


# ---------------------------------------------------------------- 核心逻辑
def images_to_pdf(files, out_path, page=None, margin_mm=0, dpi=150, max_side=0):
    """把图片列表写成 PDF。page 为 None 时每页使用图片原始尺寸。"""
    pages = []
    for f in files:
        try:
            img = load_as_rgb(f)
        except Exception as e:
            print(f"[跳过] 无法读取 {f}：{e}", file=sys.stderr)
            continue

        img = shrink(img, max_side)
        if page:
            img = fit_on_page(img, page, margin_mm, dpi)
        pages.append(img)
        print(f"  已加入：{os.path.basename(f)}  {img.width}x{img.height}")

    if not pages:
        raise RuntimeError("没有可用的图片，PDF 未生成。")

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)

    pages[0].save(
        out_path, "PDF",
        resolution=dpi,          # 决定图片在 PDF 中的物理尺寸
        save_all=True,
        append_images=pages[1:],
    )
    return len(pages)


# ---------------------------------------------------------------- 图形界面
def run_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox

    root = tk.Tk()
    root.withdraw()

    files = filedialog.askopenfilenames(
        title="选择图片（Ctrl/Shift 可多选）",
        filetypes=[
            ("图片文件", "*.jpg *.jpeg *.png *.bmp *.gif *.webp *.tif *.tiff"),
            ("所有文件", "*.*"),
        ],
    )
    if not files:
        return

    out = filedialog.asksaveasfilename(
        title="保存为 PDF",
        defaultextension=".pdf",
        initialfile="output.pdf",
        filetypes=[("PDF 文件", "*.pdf")],
    )
    if not out:
        return

    ordered = sorted(files, key=lambda f: natural_key(os.path.basename(f)))
    try:
        n = images_to_pdf(ordered, out, page=None, dpi=150)
    except Exception as e:
        messagebox.showerror("", str(e))
        return
    messagebox.showinfo("", f"已生成 {n} 页 PDF：\n{out}")


# ---------------------------------------------------------------- 入口
def main():
    ap = argparse.ArgumentParser(
        description="把多张图片合并成一个 PDF",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("inputs", nargs="*", help="图片文件或包含图片的目录")
    ap.add_argument("-o", "--output", default="output.pdf", help="输出 PDF 路径（默认 output.pdf）")
    ap.add_argument("--gui", action="store_true", help="打开图形界面选择图片")
    ap.add_argument("--page", default=None,
                    help="统一页面尺寸：A4 / A3 / A5 / Letter / Legal（不填则用图片原始尺寸）")
    ap.add_argument("--margin", type=float, default=0, help="页边距，单位 mm（配合 --page）")
    ap.add_argument("--dpi", type=int, default=150, help="输出分辨率，默认 150")
    ap.add_argument("--max-size", type=int, default=0,
                    help="限制图片长边像素（如 2000），用来控制 PDF 体积；0 表示不限制")
    ap.add_argument("--no-sort", action="store_true", help="保持命令行给出的顺序，不自动排序")
    args = ap.parse_args()

    if args.margin < 0:
        sys.exit("--margin 不能小于 0")
    if args.dpi <= 0:
        sys.exit("--dpi 必须大于 0")
    if args.max_size < 0:
        sys.exit("--max-size 不能小于 0")

    # 没给参数或者指定 --gui，就走图形界面
    if args.gui or not args.inputs:
        run_gui()
        return

    page = None
    if args.page:
        page = PAGE_SIZES.get(args.page.upper())
        if page is None:
            sys.exit(f"不支持的页面尺寸：{args.page}，可选：{', '.join(PAGE_SIZES)}")

    files = collect_images(args.inputs, do_sort=not args.no_sort)
    if not files:
        sys.exit("Not Found Pictures ")

    print(f"共 {len(files)} ")
    try:
        n = images_to_pdf(files, args.output, page=page,
                          margin_mm=args.margin, dpi=args.dpi,
                          max_side=args.max_size)
    except Exception as e:
        sys.exit(f"：{e}")

    size_kb = os.path.getsize(args.output) / 1024
    print(f"\n ：{args.output}（{n} ，{size_kb:.1f} KB）")


if __name__ == "__main__":
    main()
