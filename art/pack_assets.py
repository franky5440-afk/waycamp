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


TONES = ("day", "dusk", "night", "midnight")
base = "dusk"  # 座標與天色無關，營火、頭像、小鎮也共用這一套
scene = json.loads((tmp / base / "camp.json").read_text())
people = json.loads((tmp / base / "people-crop.json").read_text())
jobs = sorted(p.stem[:-2] for p in (tmp / base).glob("*-l.png"))
for tone in TONES:
    (out / tone).mkdir(parents=True, exist_ok=True)
    for cam in scene["cameras"]:
        convert(f"{tone}/sky-{cam}.png", f"{tone}/sky-{cam}.webp", "scale=744:408:flags=lanczos")
        # 光暈會把白天的亮部整片洗白，只給有燈火的天色用
        convert(f"{tone}/land-{cam}.png", f"{tone}/land-{cam}.webp",
                ("" if tone == "day" else BLOOM) + "scale=744:408:flags=lanczos")
    for job in jobs:
        for side in "lr":
            convert(f"{tone}/{job}-{side}.png", f"{tone}/{job}-{side}.webp", crop(people[side], 200, 300))
for job in jobs:
    convert(f"{base}/{job}-r.png", f"head-{job}.webp", crop(people["head"], 96, 96))
fire = json.loads((tmp / base / "fire-crop.json").read_text())
for level in range(1, 6):
    for frame in range(4):
        convert(f"{base}/fire-{level}-{frame}.png", f"fire-{level}-{frame}.webp", crop(fire, 160, 327))
convert(f"{base}/town.png", "town.webp", "scale=2000:840")
scene["town"] = json.loads((tmp / base / "town.json").read_text())
(out / "scene.json").write_text(json.dumps(scene, ensure_ascii=False, separators=(",", ":")) + "\n")
