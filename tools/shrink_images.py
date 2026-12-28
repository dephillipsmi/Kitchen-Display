#!/usr/bin/env python3
"""Make screen-sized copies of your sleep pictures. Originals are never changed.

    pip install pillow
    python3 shrink_images.py  <folder with your big pictures>  <output folder>  [max_width] [max_height] [quality]

Defaults: fit inside 1920 x 1080, JPEG quality 85, which gives roughly 150 to 500 KB per picture.
Put the output folder's files in the app's assets/images/ (or point the output folder there).
The photo's rotation (EXIF) is applied, the picture is never cropped or stretched, and a picture that is
already smaller than the limit is only re-saved if that makes it smaller."""
import os, sys
from PIL import Image, ImageOps

EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 1
    src, dst = argv[1], argv[2]
    mw = int(argv[3]) if len(argv) > 3 else 1920
    mh = int(argv[4]) if len(argv) > 4 else 1080
    q = int(argv[5]) if len(argv) > 5 else 85
    os.makedirs(dst, exist_ok=True)
    total_in = total_out = n = 0
    for name in sorted(os.listdir(src)):
        p = os.path.join(src, name)
        if name.startswith(".") or not os.path.isfile(p) or not name.lower().endswith(EXTS):
            continue
        out = os.path.join(dst, os.path.splitext(name)[0] + ".jpg")
        if os.path.abspath(out) == os.path.abspath(p):
            print("skip (output would overwrite the original):", name)
            continue
        try:
            with Image.open(p) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", im.size, (0, 0, 0))
                    im = im.convert("RGBA"); bg.paste(im, mask=im.split()[-1]); im = bg
                else:
                    im = im.convert("RGB")
                im.thumbnail((mw, mh), Image.LANCZOS)          # only ever makes it smaller
                im.save(out, "JPEG", quality=q, optimize=True, progressive=True)
        except Exception as e:
            print("FAILED", name, e)
            continue
        a, b = os.path.getsize(p), os.path.getsize(out)
        total_in += a; total_out += b; n += 1
        print("%-40s %6.1f MB -> %5.0f KB" % (name[:40], a / 1e6, b / 1e3))
    print("%d pictures, %.1f MB -> %.1f MB" % (n, total_in / 1e6, total_out / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
