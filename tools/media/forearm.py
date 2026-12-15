"""The README's opening GIF: change one number in examples/forearm/src/forearm.vey and the part, its mass and its checks
follow.

    python tools/media/forearm.py out/forearm

For each length from 140 mm to 240 mm in 5 mm steps, Veyra builds the part (STL) and evaluates the file; MuJoCo
renders the part, and each frame shows the source beside it with the length highlighted and what `veyra eval` said.
Writes OUT.mp4 and OUT.gif.
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "examples" / "forearm" / "src" / "forearm.vey"
LINE = "export const length    = 180 mm ± 0.15 mm;"

W, H = 1280, 640
CODE_W = 640
BG = (24, 28, 38)
FG = (212, 216, 224)
DIM = (120, 128, 142)
KEY = (198, 146, 234)
NUM = (247, 168, 92)
OK = (126, 211, 140)
BAD = (240, 110, 110)
HL = (52, 60, 82)

SHOWN = [  # what the code panel shows: the file's essentials
    "module forearm {",
    "    export const length    = {L} mm ± 0.15 mm;",
    "    export const width     = 30 mm;",
    "    export const thickness = 8 mm;",
    "    export const bore      = 12 mm + 0.018 mm - 0 mm tol;",
    "",
    "    export @cad module parts {",
    "        import std.cad as cad;",
    "        const bar = cad.box(size: [length + width, width, thickness]);",
    "        const rounded = cad.fillet_edges(bar, radius: 14.9 mm);",
    "        ... two bores, named shoulder_bore and elbow_bore",
    "        export const mass = cad.mass(forearm, density: pla);",
    "    }",
    "",
    "    export const fits_printer = nominal(length) + width < 220 mm;",
    "    export const light_enough = parts.mass < 0.1 kg;",
    "}",
]


def veyra(*args: str) -> str:
    p = subprocess.run([sys.executable, "-m", "veyra", *args], capture_output=True, text=True, encoding="utf-8",
                       cwd=ROOT, env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"})
    if p.returncode != 0:
        raise SystemExit(p.stdout + p.stderr)
    return p.stdout


def built(work: Path, length: int) -> tuple[Path, dict]:
    src = work / f"forearm_{length}.vey"
    text = SOURCE.read_text(encoding="utf-8")
    assert LINE in text, "forearm.vey changed: update LINE"
    src.write_text(text.replace(LINE, LINE.replace("180 mm", f"{length} mm")), encoding="utf-8")
    out = work / f"b{length}"
    if not (out / "parts_forearm.stl").is_file():
        veyra("build", str(src), "--out", str(out), "--clean")
    said = {}
    for line in veyra("eval", str(src)).splitlines():
        m = re.match(r"^(\S+)\s+= (.*)$", line)
        if m:
            said[m.group(1)] = m.group(2).strip()
    return out / "parts_forearm.stl", said


def render_parts(stls: dict, size: int, angle_of) -> dict:
    """Each length's part rendered by MuJoCo, keyed by (length, frame)."""
    import mujoco

    assets = "\n".join(f'<mesh name="m{L}" file="{p.as_posix()}" scale="0.001 0.001 0.001"/>' for L, p in stls.items())
    geoms = "\n".join(f'<geom name="g{L}" type="mesh" mesh="m{L}" material="pla" rgba="0 0 0 0" contype="0" conaffinity="0"/>'
                      for L in stls)
    xml = f"""<mujoco>
  <visual><headlight ambient="0.30 0.30 0.32" diffuse="0.45 0.45 0.45" specular="0.15 0.15 0.15"/>
    <quality shadowsize="4096"/><global offwidth="{size[0]}" offheight="{size[1]}"/></visual>
  <asset>
    <texture name="sky" type="skybox" builtin="gradient" rgb1="0.12 0.14 0.19" rgb2="0.09 0.11 0.15" width="256" height="256"/>
    <texture name="grid" type="2d" builtin="checker" rgb1="0.16 0.18 0.23" rgb2="0.13 0.15 0.20" width="256" height="256"/>
    <material name="floor" texture="grid" texrepeat="60 60" reflectance="0.15"/>
    <material name="pla" specular="0.35" shininess="0.6" reflectance="0.05"/>
    {assets}
  </asset>
  <worldbody>
    <light pos="0.25 -0.35 0.6" dir="-0.35 0.5 -1" diffuse="0.8 0.8 0.8" castshadow="true"/>
    <light pos="-0.4 0.3 0.5" dir="0.5 -0.3 -1" diffuse="0.25 0.27 0.32" castshadow="false"/>
    <geom type="plane" size="3 3 0.1" material="floor" pos="0 0 -0.004"/>
    {geoms}
  </worldbody>
</mujoco>"""
    m = mujoco.MjModel.from_xml_string(xml)
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    r = mujoco.Renderer(m, height=size[1], width=size[0])
    cam = mujoco.MjvCamera()
    cam.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam.lookat[:] = [0, 0, 0]
    cam.distance, cam.elevation = 0.40, -48.0
    gid = {L: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"g{L}") for L in stls}
    return m, d, r, cam, gid


def main(argv: list[str]) -> int:
    import imageio.v2 as imageio
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    out = Path(argv[0])
    work = out.parent / (out.name + "_work")
    work.mkdir(parents=True, exist_ok=True)
    lengths = list(range(140, 245, 5))
    stls, said = {}, {}
    for L in lengths:
        stls[L], said[L] = built(work, L)
        print(f"{L} mm: mass {said[L].get('parts.mass')}, fits_printer {said[L].get('fits_printer')}", file=sys.stderr)

    # the story: hold at 180, grow to 240 (too long for the printer), shrink to 140, back to 180
    fps = 24
    hold = [180] * 30
    seq = hold + [L for L in lengths if 180 < L <= 240 for _ in range(2)] + [240] * 30
    seq += [L for L in reversed(lengths) if 140 <= L < 240 for _ in range(2)] + [140] * 24
    seq += [L for L in lengths if 140 < L <= 180 for _ in range(2)] + [180] * 12

    size = (W - CODE_W, H)
    m, d, r, cam, gid = render_parts(stls, size, None)
    font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 15)
    bold = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 15)
    title = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 22)
    frames = []
    for k, L in enumerate(seq):
        for g, i in gid.items():
            m.geom_rgba[i] = [0.93, 0.55, 0.16, 1.0] if g == L else [0, 0, 0, 0]
        cam.azimuth = 100 + 14 * math.sin(2 * math.pi * k / len(seq))
        r.update_scene(d, camera=cam)
        part = Image.fromarray(r.render())
        img = Image.new("RGB", (W, H), BG)
        img.paste(part, (CODE_W, 0))
        dr = ImageDraw.Draw(img)
        dr.text((28, 22), "forearm.vey", font=title, fill=FG)
        y = 66
        for line in SHOWN:
            if "{L}" in line:
                dr.rectangle((16, y - 3, CODE_W - 12, y + 19), fill=HL)
                pre, post = line.split("{L}")
                dr.text((28, y), pre, font=font, fill=FG)
                x = 28 + dr.textlength(pre, font=font)
                dr.text((x, y), str(L), font=bold, fill=NUM)
                dr.text((x + dr.textlength(str(L), font=bold), y), post, font=font, fill=FG)
            else:
                dr.text((28, y), line, font=font, fill=DIM if line.strip().startswith("...") else FG)
            y += 22
        y += 16
        dr.text((28, y), "$ veyra eval forearm.vey", font=font, fill=DIM)
        y += 26
        v = said[L]
        rows = [("parts.mass   ", v.get("parts.mass", ""), FG), ("parts.pitch  ", v.get("parts.pitch", ""), FG),
                ("fits_printer ", v.get("fits_printer", ""), OK if v.get("fits_printer") == "true" else BAD),
                ("light_enough ", v.get("light_enough", ""), OK if v.get("light_enough") == "true" else BAD)]
        for name, val, col in rows:
            dr.text((28, y), name + "= ", font=font, fill=FG)
            dr.text((28 + dr.textlength(name + "= ", font=font), y), val, font=bold, fill=col)
            y += 22
        dr.line((CODE_W, 0, CODE_W, H), fill=(40, 46, 60), width=2)
        frames.append(np.asarray(img))
    imageio.mimwrite(str(out) + ".mp4", frames, fps=fps, quality=9, macro_block_size=8)
    small = [Image.fromarray(f).resize((W * 3 // 4, H * 3 // 4), Image.LANCZOS) for f in frames[::2]]
    pal = Image.fromarray(frames[len(frames) // 3]).resize((W * 3 // 4, H * 3 // 4)).quantize(colors=96, method=Image.Quantize.MEDIANCUT)
    gif = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in small]
    gif[0].save(str(out) + ".gif", save_all=True, append_images=gif[1:], duration=int(2000 / fps), loop=0, optimize=True)
    print(f"{len(frames)} frames: {out}.mp4, {out}.gif ({Path(str(out) + '.gif').stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
