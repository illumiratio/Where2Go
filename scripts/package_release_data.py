"""将 web/data/cities/<city>/*.bin (graph.bin / mask.bin) 打包为 GitHub Release 资产。

输出:
  dist/where2go-data.tar.gz

用法:
  python scripts/package_release_data.py
"""
import hashlib
import os
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITIES_DIR = os.path.join(ROOT, "web", "data", "cities")
OUT_DIR = os.path.join(ROOT, "dist")
OUT_FILE = os.path.join(OUT_DIR, "where2go-data.tar.gz")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    files = []
    raw_bytes = 0
    for cid in sorted(os.listdir(CITIES_DIR)):
        cdir = os.path.join(CITIES_DIR, cid)
        if not os.path.isdir(cdir):
            continue
        for fn in sorted(os.listdir(cdir)):
            if fn.endswith(".bin"):
                full = os.path.join(cdir, fn)
                arc = f"web/data/cities/{cid}/{fn}"
                files.append((full, arc))
                raw_bytes += os.path.getsize(full)

    if not files:
        raise SystemExit("未找到任何 web/data/cities/*/*.bin 文件")

    with tarfile.open(OUT_FILE, "w:gz", compresslevel=9) as tf:
        for full, arc in files:
            tf.add(full, arcname=arc)

    gz_bytes = os.path.getsize(OUT_FILE)
    h = hashlib.sha256()
    with open(OUT_FILE, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)

    print(f"Packed {len(files)} .bin files -> {OUT_FILE}")
    print(f"  raw size:        {raw_bytes / 1024 / 1024:.2f} MB")
    print(f"  compressed size: {gz_bytes / 1024 / 1024:.2f} MB ({gz_bytes / raw_bytes * 100:.1f}%)")
    print(f"  sha256:          {h.hexdigest()}")
    print("\n下一步（上传到 GitHub Release）:")
    print("  gh release create data-v1 dist/where2go-data.tar.gz --title \"City Binary Data v1\" --notes \"10 cities graph.bin + mask.bin\"")


if __name__ == "__main__":
    main()
