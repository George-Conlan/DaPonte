"""A walking robot from an example, rendered by MuJoCo for the README and videos.

    python tools/media/walk.py examples/spider.vey legs.tripod out/spider_walk --cycles 4

Evaluates the source, takes the gait it names (a kin.gait), walks it on a floor in MuJoCo exactly as kin.walk does,
and renders it offscreen with a camera that follows the body: OUT.mp4 and a small looping OUT.gif. The model is
Veyra's own MJCF, dressed only for the picture (thicker, coloured legs, a body plate, a floor and lights).
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("VEYRA_EVAL", "python")

from veyra.driver import check_text, evaluate  # noqa: E402

LEG = "0.93 0.55 0.16 1"  # warm orange
BODY = "0.17 0.24 0.38 1"  # Veyra's dark blue
FOOT = "0.10 0.10 0.12 1"

SCENE = """
  <visual>
    <headlight ambient="0.32 0.32 0.34" diffuse="0.38 0.38 0.38" specular="0.05 0.05 0.05"/>
    <quality shadowsize="4096"/>
    <global offwidth="1280" offheight="720"/>
  </visual>
  <asset>
    <texture name="sky" type="skybox" builtin="gradient" rgb1="0.96 0.97 0.99" rgb2="0.80 0.85 0.92" width="512" height="512"/>
    <texture name="grid" type="2d" builtin="checker" rgb1="0.92 0.93 0.95" rgb2="0.84 0.86 0.89" width="512" height="512"/>
    <material name="floor" texture="grid" texrepeat="400 400" reflectance="0.04"/>
  </asset>
"""


def gait_of(source: Path, name: str):
    result = check_text(source.read_text(encoding="utf-8"), str(source))
    if not result.ok:
        raise SystemExit("\n".join(d.render() for d in result.diags))
    ev = evaluate(result)
    for sym, value in ev.values:
        if sym.qualified.endswith("." + name) or sym.qualified == name:
            return value
    raise SystemExit(f"{source} has no constant {name}")


def dressed(xml: str) -> str:
    """Veyra's MJCF made good to look at: thicker coloured capsules, a body plate, a floor, a sky and a light."""
    xml = re.sub(r'(<geom type="capsule"[^>]*?)size="[0-9.e-]+"', r'\1size="0.0075" rgba="' + LEG + '"', xml)
    xml = xml.replace("<worldbody>", SCENE.strip() + "\n  <worldbody>\n"
                      '    <light pos="0.4 -0.6 1.6" dir="-0.25 0.35 -1" diffuse="0.6 0.6 0.6" specular="0.1 0.1 0.1" castshadow="true"/>', 1)
    return xml.replace('<geom name="floor" type="plane" size="5 5 0.1"', '<geom name="floor" type="plane" size="20 20 0.1" material="floor"', 1)


def body_plate(xml: str, mounts: list) -> str:
    """A plate under the legs' mounts, on the floating base, so the robot reads as one body."""
    xs, ys = [m[0] for m in mounts], [m[1] for m in mounts]
    hx, hy = (max(xs) - min(xs)) / 2 + 0.014, (max(ys) - min(ys)) / 2 + 0.006
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    plate = (f'<geom type="box" pos="{cx:.4f} {cy:.4f} 0.004" size="{hx:.4f} {hy:.4f} 0.009" rgba="{BODY}" '
             f'contype="0" conaffinity="0" mass="0"/>')
    return re.sub(r'(<freejoint[^>]*/>)', r'\1\n      ' + plate, xml, count=1)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("gait")
    ap.add_argument("out")
    ap.add_argument("--cycles", type=int, default=4)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--size", default="1280x720")
    a = ap.parse_args(argv)

    import imageio.v2 as imageio
    import mujoco
    import numpy as np
    from PIL import Image

    from veyra import std_kinematics as K

    g = gait_of(ROOT / a.source if not Path(a.source).is_absolute() else Path(a.source), a.gait)
    tree = g.tree
    q0 = g.qs[0]
    fr = tree.frames(q0)
    low = min(fr[b.name][3][2] for b in tree.branches if not tree.descendants(b.name))
    xml = K.mjcf(tree, floating=True, height=-low + 0.002, kp=50.0)
    mounts = [b.mount for b in tree.branches if getattr(b, "mount", None) is not None]
    xml = body_plate(dressed(xml), mounts)
    m = mujoco.MjModel.from_xml_string(xml)
    d = mujoco.MjData(m)
    jids = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n) for n in tree.names]
    aids = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, n + "_servo") for n in tree.names]
    for j, act, v in zip(jids, aids, q0):
        d.qpos[m.jnt_qposadr[j]] = v
        d.ctrl[act] = v
    mujoco.mj_forward(m, d)
    for _ in range(int(0.5 / m.opt.timestep)):  # settle, as kin.walk does
        mujoco.mj_step(m, d)

    w, h = (int(x) for x in a.size.split("x"))
    renderer = mujoco.Renderer(m, height=h, width=w)
    cam = mujoco.MjvCamera()
    cam.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam.distance, cam.elevation = 0.42, -22.0
    option = mujoco.MjvOption()
    frames = []
    dur = a.cycles * g.cycle
    steps = int(round(dur / m.opt.timestep))
    every = max(1, int(round(1 / (a.fps * m.opt.timestep))))
    for k in range(steps):
        q = g.q_at(k * m.opt.timestep)
        for act, v in zip(aids, q):
            d.ctrl[act] = v
        mujoco.mj_step(m, d)
        if k % every == 0:
            t = k * m.opt.timestep
            cam.lookat[:] = [d.qpos[0], d.qpos[1], 0.03]
            cam.azimuth = 125.0 + 25.0 * math.sin(2 * math.pi * t / dur)  # a slow sweep around the robot
            renderer.update_scene(d, camera=cam, scene_option=option)
            frames.append(renderer.render().copy())
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    imageio.mimwrite(str(out) + ".mp4", frames, fps=a.fps, quality=9, macro_block_size=8)
    small = [Image.fromarray(f).resize((w * 2 // 5, h * 2 // 5), Image.LANCZOS) for f in frames[::2]]
    pal = small[len(small) // 2].quantize(colors=128, method=Image.Quantize.MEDIANCUT)
    gif = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in small]
    gif[0].save(str(out) + ".gif", save_all=True, append_images=gif[1:], duration=int(2000 / a.fps), loop=0,
                optimize=True)
    print(f"{len(frames)} frames: {out}.mp4 ({(Path(str(out) + '.mp4').stat().st_size) // 1024} KB), "
          f"{out}.gif ({(Path(str(out) + '.gif').stat().st_size) // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
