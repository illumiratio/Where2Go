"""从 GitHub Release 下载并解压 10 城二进制路网/掩膜数据包 (graph.bin / mask.bin)。

兼容 Windows / macOS / Linux，仅使用 Python 标准库。

用法:
  python scripts/download_data.py
  python scripts/download_data.py --tag data-v1
  python scripts/download_data.py --repo illumiratio/Where2Go
  python scripts/download_data.py --archive dist/where2go-data.tar.gz   # 本地离线解压测试
"""
import argparse
import os
import tarfile
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_REPO = "illumiratio/Where2Go"
ASSET_NAME = "where2go-data.tar.gz"


def safe_extract(tf, target_root):
    abs_root = os.path.abspath(target_root)
    count = 0
    for member in tf.getmembers():
        # 仅允许解压到 web/data/cities/<city>/*.bin，防止路径穿越
        norm = member.name.replace("\\", "/").lstrip("./")
        if not norm.startswith("web/data/cities/") or not norm.endswith(".bin") or ".." in norm.split("/"):
            raise ValueError(f"拒绝解压非预期路径: {member.name}")
        dest = os.path.abspath(os.path.join(abs_root, norm))
        if not dest.startswith(abs_root + os.sep):
            raise ValueError(f"拒绝越界路径: {member.name}")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        src = tf.extractfile(member)
        if src is None:
            continue
        with src, open(dest, "wb") as out:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        count += 1
    return count


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--tag", help="指定 Release tag，不填则自动下载 latest")
    ap.add_argument("--url", help="自定义下载直链")
    ap.add_argument("--archive", help="直接从本地 tar.gz 解压（用于校验/离线安装）")
    args = ap.parse_args()

    if args.archive:
        with tarfile.open(args.archive, "r:gz") as tf:
            n = safe_extract(tf, ROOT)
        print(f"Extracted {n} .bin files from {args.archive}")
        return

    if args.url:
        url = args.url
    elif args.tag:
        url = f"https://github.com/{args.repo}/releases/download/{args.tag}/{ASSET_NAME}"
    else:
        url = f"https://github.com/{args.repo}/releases/latest/download/{ASSET_NAME}"

    print(f"Downloading {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "Where2Go-Downloader/1.0"})
    with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        with urllib.request.urlopen(req, timeout=180) as r, open(tmp_path, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                if total:
                    print(f"\r  {got / 1024 / 1024:.1f} / {total / 1024 / 1024:.1f} MB ({got * 100 // total}%)", end="", flush=True)
        print()
        with tarfile.open(tmp_path, "r:gz") as tf:
            n = safe_extract(tf, ROOT)
        print(f"Done! Extracted {n} .bin files into web/data/cities/")
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


if __name__ == "__main__":
    main()
