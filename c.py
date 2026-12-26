#!/usr/bin/env python3
"""
deb2pkgbuild.py — 从 .deb 文件生成 Arch Linux PKGBUILD 框架
用法: python3 deb2pkgbuild.py package.deb [-o OUTPUT_DIR]
"""

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from email.parser import HeaderParser
from pathlib import Path


# ---------- 1. 解包 .deb（ar 归档） ----------
def extract_ar(deb_path: Path, workdir: Path):
    """用 ar 解出 debian-binary, control.tar.*, data.tar.*"""
    subprocess.run(["ar", "x", str(deb_path)], cwd=workdir, check=True)


def find_member(workdir: Path, prefix: str) -> Path:
    for f in workdir.iterdir():
        if f.name.startswith(prefix):
            return f
    raise FileNotFoundError(f"找不到 {prefix}.*")

def extract_tar(member: Path, dest: Path, compression: str = None):
    """解压 tar 成员，自动处理 gz/xz/zst/bz2/lzma"""
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(member, "r:*") as tf:
        try:
            # Python 3.12+：deb 包中常见绝对路径符号链接，用 fully_trusted 放行
            tf.extractall(dest, filter="fully_trusted")
        except TypeError:
            # Python < 3.12 没有 filter 参数
            tf.extractall(dest)



# ---------- 2. 解析 control 文件 ----------
def parse_control(control_dir: Path) -> dict:
    control_file = control_dir / "control"
    if not control_file.exists():
        raise FileNotFoundError("control 文件不存在")
    text = control_file.read_text(encoding="utf-8")
    parser = HeaderParser()
    msg = parser.parsestr(text)
    return {k: v.strip() for k, v in msg.items()}


# ---------- 3. 依赖转换（基础版，需手动修正） ----------
def translate_dep(dep: str) -> str:
    """
    将单个 Debian 依赖规格转为 Arch 形式。
    仅做最基础处理：去掉版本约束中的 '>=', '<<', '=' 等，
    保留包名；如有 '|' 则取第一个备选。
    """
    # 取第一个备选项
    if "|" in dep:
        dep = dep.split("|")[0].strip()
    # 去掉架构限定，例如 foo:amd64
    if ":" in dep:
        dep = dep.split(":")[0].strip()
    # 提取包名（第一个空格或括号前）
    pkg = dep.split()[0].split("(")[0].strip()
    return pkg


def parse_depends(depends_str: str) -> list[str]:
    if not depends_str:
        return []
    # Debian 依赖用逗号分隔
    items = [x.strip() for x in depends_str.split(",")]
    return [translate_dep(x) for x in items if x]


# ---------- 4. 生成 PKGBUILD ----------
PKGBUILD_TEMPLATE = """\
# Maintainer: Your Name <you@example.com>
pkgname={pkgname}
pkgver={pkgver}
pkgrel={pkgrel}
pkgdesc="{pkgdesc}"
arch=('{arch}')
url="{url}"
license=('custom')
depends=({depends})
options=('!strip')

source=()
sha256sums=()

package() {{
    # 安装 data.tar 中的全部文件
    cp -a "$startdir/data/." "$pkgdir/"
}}
"""


def generate_pkgbuild(meta: dict, data_dir: Path, outdir: Path) -> Path:
    pkgname = meta.get("Package", "unknown").strip().lower()
    pkgname = re.sub(r"[^a-z0-9@._+-]", "-", pkgname) or "unknown"
    pkgver = meta.get("Version", "0.0.0").split(":", 1)[-1].split("-", 1)[0]
    pkgver = re.sub(r"[^a-zA-Z0-9._+]", "_", pkgver)
    if not pkgver:
        pkgver = "0.0.0"
    pkgrel = "1"
    pkgdesc = " ".join(meta.get("Description", "").split())
    pkgdesc = pkgdesc.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")
    if len(pkgdesc) > 200:
        pkgdesc = pkgdesc[:197] + "..."

    arch = "x86_64"  # 从 .deb 的 Architecture 字段推断，见下方说明
    deb_arch = meta.get("Architecture", "")
    if deb_arch in ("amd64",):
        arch = "x86_64"
    elif deb_arch in ("i386", "i686"):
        arch = "i686"
    elif deb_arch in ("arm64", "aarch64"):
        arch = "aarch64"
    elif deb_arch in ("armhf",):
        arch = "armv7h"
    elif deb_arch == "all":
        arch = "any"

    url = meta.get("Homepage", "").replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")
    depends_list = parse_depends(meta.get("Depends", ""))
    depends_str = " ".join(f"'{d}'" for d in depends_list)

    content = PKGBUILD_TEMPLATE.format(
        pkgname=pkgname,
        pkgver=pkgver,
        pkgrel=pkgrel,
        pkgdesc=pkgdesc,
        arch=arch,
        url=url,
        depends=depends_str,
    )

    pkgbuild_path = outdir / "PKGBUILD"
    pkgbuild_path.write_text(content, encoding="utf-8")
    return pkgbuild_path


# ---------- 5. 主流程 ----------
def main():
    ap = argparse.ArgumentParser(description="从 .deb 生成 PKGBUILD")
    ap.add_argument("deb", type=Path, help="输入 .deb 文件")
    ap.add_argument("-o", "--output", type=Path, default=Path("./pkgbuild-out"),
                    help="输出目录（默认 ./pkgbuild-out）")
    args = ap.parse_args()

    deb_path = args.deb.resolve()
    if not deb_path.exists():
        sys.exit(f"文件不存在: {deb_path}")

    outdir = args.output.resolve()
    outdir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="deb2pkgbuild-") as workdir_name:
        workdir = Path(workdir_name)

        # 1) ar 解包
        extract_ar(deb_path, workdir)

        # 2) 解 control.tar.*
        control_member = find_member(workdir, "control.tar")
        control_dir = workdir / "control"
        extract_tar(control_member, control_dir)

        # 3) 解析 control
        meta = parse_control(control_dir)
        print("解析到的 control 字段:")
        for k, v in meta.items():
            print(f"  {k}: {v}")

        # 4) 解 data.tar.* 到 data/
        data_member = find_member(workdir, "data.tar")
        data_dir = outdir / "data"
        extract_tar(data_member, data_dir)

        # 5) 生成 PKGBUILD
        pkgbuild_path = generate_pkgbuild(meta, data_dir, outdir)
        print(f"\nPKGBUILD 已生成: {pkgbuild_path}")

    # 7) 提示后续步骤
    print(f"""
下一步:
  cd {outdir}
  makepkg -si

注意:
  - 依赖已做基础转换，但很可能需要根据 Arch 包名手动修正。
  - data/ 目录中的文件由 PKGBUILD 直接复制，没有执行 .deb 的维护者脚本
    (preinst/postinst 等)。如果软件依赖这些脚本，需要手动处理。
  - 建议用 namcap PKGBUILD 和 shellcheck PKGBUILD 检查。
""")


if __name__ == "__main__":
    main()
