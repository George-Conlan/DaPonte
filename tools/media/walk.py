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

LEG = "0.95 0.53 0.13 1"  # anodised orange
SHELL = "0.13 0.14 0.16 1"  # graphite
SERVO = "0.06 0.06 0.07 1"
RUBBER = "0.04 0.04 0.04 1"
EYE = "0.85 0.12 0.10 1"
ACCENT = "0.95 0.53 0.13 1"

SCENE = """
  <visual>
    <headlight ambient="0.30 0.30 0.32" diffuse="0.40 0.40 0.40" specular="0.08 0.08 0.08"/>
    <quality shadowsize="4096" offsamples="8"/>
    <global offwidth="1280" offheight="720"/>
  </visual>
  <asset>
    <texture name="sky" type="skybox" builtin="gradient" rgb1="0.96 0.97 0.99" rgb2="0.80 0.85 0.92" width="512" height="512"/>
    <texture name="grid" type="2d" builtin="checker" rgb1="0.92 0.93 0.95" rgb2="0.85 0.87 0.90" width="512" height="512"/>
    <material name="floor" texture="grid" texrepeat="300 300" reflectance="0.05"/>
    <material name="shell" rgba="0.13 0.14 0.16 1" specular="0.6" shininess="0.7" reflectance="0.08"/>
    <material name="leg" rgba="0.95 0.53 0.13 1" specular="0.5" shininess="0.6"/>
    <material name="servo" rgba="0.06 0.06 0.07 1" specular="0.3" shininess="0.4"/>
  </asset>
"""

VIS = 'contype="0" conaffinity="0" mass="0"'
AXES = {"1 0 0": "x", "0 1 0": "y", "0 0 1": "z"}


def _knuckle(axis: str, r: float, half: float) -> str:
    """A servo's round housing at a joint, along its axis."""
    a = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    f = " ".join(f"{-half * c:.4f}" for c in a) + " " + " ".join(f"{half * c:.4f}" for c in a)
    return f'<geom type="cylinder" fromto="{f}" size="{r}" material="servo" {VIS}/>'


def _segment(kind: str, axis: str, end: tuple) -> list[str]:
    """What a leg link looks like: a servo at its joint, then a bracket (coxa), a flat link (femur) or a tapered shin
    ending in a rubber foot (tibia)."""
    ex, ey, ez = end
    to = f"0 0 0 {ex:.4f} {ey:.4f} {ez:.4f}"
    if kind == "coxa":
        return [_knuckle(axis, 0.0080, 0.0080),
                f'<geom type="box" fromto="{to}" size="0.0065 0.0035" material="leg" {VIS}/>']
    if kind == "femur":
        mid = f"{ex * 0.5:.4f} {ey * 0.5:.4f} {ez * 0.5:.4f}"
        return [_knuckle(axis, 0.0070, 0.0085),
                f'<geom type="box" fromto="{to}" size="0.0075 0.0028" material="leg" {VIS}/>',
                f'<geom type="cylinder" fromto="{to}" size="0.0022" material="servo" {VIS}/>',
                f'<geom type="sphere" pos="{mid}" size="0.0042" material="servo" {VIS}/>']
    k = 0.62
    knee = f"{ex * k:.4f} {ey * k:.4f} {ez * k:.4f}"
    return [_knuckle(axis, 0.0064, 0.0080),
            f'<geom type="capsule" fromto="0 0 0 {knee}" size="0.0062" material="leg" {VIS}/>',
            f'<geom type="capsule" fromto="{knee} {ex:.4f} {ey:.4f} {ez:.4f}" size="0.0036" material="leg" {VIS}/>',
            f'<geom type="sphere" pos="{ex:.4f} {ey:.4f} {ez:.4f}" size="0.0058" rgba="{RUBBER}" {VIS}/>']


def dressed(xml: str) -> str:
    """Veyra's MJCF made good to look at: each leg link drawn as a hexapod's (servos at the joints, brackets, tapered
    shins and rubber feet), a floor, a sky and a light. Only looks: contact and masses are Veyra's own."""
    out, kind, axis = [], "", "z"
    for line in xml.split("\n"):
        m = re.search(r'<body name="[^"]*\.(\w+)"', line)
        if m:
            kind = m.group(1)
        m = re.search(r'<joint [^>]*axis="([^"]+)"', line)
        if m:
            axis = AXES.get(m.group(1), "z")
        m = re.search(r'<geom type="capsule" fromto="0 0 0 ([^"]+)"', line)
        if m:
            end = tuple(float(v) for v in m.group(1).split())
            pad = line[: len(line) - len(line.lstrip())]
            out += [pad + g for g in _segment(kind if kind in ("coxa", "femur") else "tibia", axis, end)]
            continue
        out.append(line)
    xml = "\n".join(out)
    xml = xml.replace("<worldbody>", SCENE.strip() + "\n  <worldbody>\n"
                      '    <light pos="0.4 -0.6 1.6" dir="-0.25 0.35 -1" diffuse="0.65 0.65 0.65" specular="0.15 0.15 0.15" castshadow="true"/>\n'
                      '    <light pos="-0.6 0.5 0.8" dir="0.5 -0.4 -0.6" diffuse="0.22 0.24 0.28" castshadow="false"/>', 1)
    return xml.replace('<geom name="floor" type="plane" size="5 5 0.1"', '<geom name="floor" type="plane" size="20 20 0.1" material="floor"', 1)


def body_plate(xml: str, mounts: list) -> str:
    """The body on the floating base: a graphite shell over the legs' mounts, a head with eyes in front (+x) and an
    abdomen behind, so the robot reads as a spider."""
    xs, ys = [m[0] for m in mounts], [m[1] for m in mounts]
    hx, hy = (max(xs) - min(xs)) / 2 + 0.016, (max(ys) - min(ys)) / 2 + 0.004
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    front, back = max(xs) + 0.016, min(xs) - 0.016
    g = [f'<geom type="ellipsoid" pos="{cx:.4f} {cy:.4f} 0.006" size="{hx:.4f} {hy:.4f} 0.016" material="shell" {VIS}/>',
         f'<geom type="box" pos="{cx:.4f} {cy:.4f} -0.006" size="{hx * 0.92:.4f} {hy * 0.95:.4f} 0.003" material="servo" {VIS}/>',
         f'<geom type="box" pos="{cx:.4f} {cy:.4f} 0.0215" size="{hx * 0.55:.4f} 0.0035 0.0012" rgba="{ACCENT}" {VIS}/>',
         f'<geom type="ellipsoid" pos="{front + 0.006:.4f} {cy:.4f} 0.008" size="0.017 0.019 0.013" material="shell" {VIS}/>',
         f'<geom type="ellipsoid" pos="{back - 0.022:.4f} {cy:.4f} 0.007" size="0.036 0.028 0.020" material="shell" {VIS}/>',
         f'<geom type="box" pos="{back - 0.022:.4f} {cy:.4f} 0.0268" size="0.020 0.0035 0.0012" rgba="{ACCENT}" {VIS}/>']
    for dy, dz, r in ((0.0055, 0.016, 0.0036), (-0.0055, 0.016, 0.0036), (0.0125, 0.012, 0.0026), (-0.0125, 0.012, 0.0026)):
        g.append(f'<geom type="sphere" pos="{front + 0.019:.4f} {cy + dy:.4f} {dz:.4f}" size="{r}" rgba="{EYE}" {VIS}/>')
    return re.sub(r'(<freejoint[^>]*/>)', lambda m: m.group(1) + "\n      " + "\n      ".join(g), xml, count=1)


def gait_of(source: Path, name: str):
    result = check_text(source.read_text(encoding="utf-8"), str(source))
    if not result.ok:
        raise SystemExit("\n".join(d.render() for d in result.diags))
    ev = evaluate(result)
    for sym, value in ev.values:
        if sym.qualified.endswith("." + name) or sym.qualified == name:
            return value
    raise SystemExit(f"{source} has no constant {name}")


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
    cam.distance, cam.elevation = 0.36, -20.0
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
