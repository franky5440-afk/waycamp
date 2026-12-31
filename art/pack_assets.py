"""把算好的 PNG 裁切、加光暈、轉成 webp，並合成 scene.json。"""
import json
import os
import subprocess
import sys
from pathlib import Path

tmp, out = Path(sys.argv[1]), Path(sys.argv[2])
SCALE = 4  # 算圖倍率；輸出一律 2 倍（Retina）
BLOOM = ("split=3[a][b][k];[k]alphaextract[al];[a]format=gbrp[a1];[b]format=gbrp,"
         "curves=all='0/0 0.6/0 0.85/0.6 1/1',gblur=sigma=26[c];"
         "[a1][c]blend=all_mode=screen:all_opacity=0.6[m];[m][al]alphamerge,")


def convert(src, dst, vf, quality=86):
    subprocess.run([os.environ["FFMPEG"], "-v", "error", "-y", "-i", str(tmp / src), "-vf", vf,
                    "-frames:v", "1", "-c:v", "libwebp", "-quality", str(quality), str(out / dst)], check=True)


def crop(box, width, height):
    x, y, w, h = (round(v * SCALE) for v in box)
    # 先補透明邊，裁切框才不會超出畫面
    return f"format=rgba,pad=iw+800:ih+800:400:400:color=0x00000000,crop={w}:{h}:{x + 400}:{y + 400},scale={width}:{height}:flags=lanczos"


scene = json.loads((tmp / "camp.json").read_text())
for cam in scene["cameras"]:
    convert(f"sky-{cam}.png", f"sky-{cam}.webp", "scale=744:408:flags=lanczos")
    convert(f"land-{cam}.png", f"land-{cam}.webp", BLOOM + "scale=744:408:flags=lanczos")
fire = json.loads((tmp / "fire-crop.json").read_text())
for level in range(1, 6):
    for frame in range(4):
        convert(f"fire-{level}-{frame}.png", f"fire-{level}-{frame}.webp", crop(fire, 160, 327))
people = json.loads((tmp / "people-crop.json").read_text())
for png in sorted(tmp.glob("*-[lr].png")):
    side = png.stem[-1]
    convert(png.name, png.stem + ".webp", crop(people[side], 200, 300))
    if side == "r":
        convert(png.name, f"head-{png.stem[:-2]}.webp", crop(people["head"], 96, 96))
convert("town.png", "town.webp", "scale=2000:840")
scene["town"] = json.loads((tmp / "town.json").read_text())
(out / "scene.json").write_text(json.dumps(scene, ensure_ascii=False, separators=(",", ":")) + "\n")
