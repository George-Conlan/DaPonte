"""A short overview video of Veyra, from the clips forearm.py and walk.py make.

    python tools/media/walk.py examples/spider.vey tripod out/spider_walk
    python tools/media/forearm.py out/forearm
    python tools/media/overview.py out

Title, units checked as you type (the errors are what `veyra check` prints for the code shown), the forearm, the
hexapod walking, and how to get it: OUT/veyra_overview.mp4, 1280x720.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
W, H, FPS = 1280, 720, 24
BG = (24, 28, 38)
FG = (226, 230, 238)
DIM = (130, 138, 152)
ORANGE = (247, 168, 92)
RED = (240, 110, 110)
CODE_BG = (32, 37, 50)

JOINT = """module joint {
    const arm = 0.3 m;
    const load = 20 N;
    export const torque: Torque = arm * load;
    export const stored: Energy = torque;
    export const reach = arm + 2 s;
}
"""


def fonts():
    from PIL import ImageFont

    f = lambda name, s: ImageFont.truetype(f"C:/Windows/Fonts/{name}", s)  # noqa: E731
    return {"title": f("segoeuib.ttf", 64), "sub": f("segoeui.ttf", 28), "cap": f("segoeuib.ttf", 30),
            "code": f("consola.ttf", 22), "codeb": f("consolab.ttf", 22), "small": f("segoeui.ttf", 22)}


def card(draw_fn):
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W, H), BG)
    draw_fn(ImageDraw.Draw(img), img)
    return img


def checked(work: Path) -> str:
    src = work / "joint.vey"
    src.write_text(JOINT, encoding="utf-8")
    p = subprocess.run([sys.executable, "-m", "veyra", "check", "joint.vey"], capture_output=True, text=True,
                       encoding="utf-8", cwd=work,
                       env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"})
    return p.stdout + p.stderr


def clip(path: Path, caption: str, F, seconds: float | None = None):
    """A rendered clip, fitted to 1280x720 with a caption bar along the bottom."""
    import imageio.v2 as imageio
    from PIL import Image, ImageDraw

    out = []
    r = imageio.get_reader(str(path))
    for i, fr in enumerate(r):
        if seconds is not None and i >= seconds * FPS:
            break
        im = Image.fromarray(fr)
        im = im.resize((W, int(im.height * W / im.width)), Image.LANCZOS)
        frame = Image.new("RGB", (W, H), BG)
        frame.paste(im.crop((0, 0, W, min(im.height, H - 72))), (0, 0))
        dr = ImageDraw.Draw(frame)
        dr.rectangle((0, H - 72, W, H), fill=BG)
        dr.text((W // 2, H - 36), caption, font=F["cap"], fill=FG, anchor="mm")
        out.append(frame)
    r.close()
    return out


def main(argv: list[str]) -> int:
    import imageio.v2 as imageio
    import numpy as np

    out = Path(argv[0])
    work = out / "overview_work"
    work.mkdir(parents=True, exist_ok=True)
    F = fonts()
    frames = []

    def hold(img, seconds):
        frames.extend([img] * int(seconds * FPS))

    def title(d, img):
        d.text((W // 2, 300), "Veyra", font=F["title"], fill=FG, anchor="mm")
        d.text((W // 2, 370), "Describe a machine once.", font=F["sub"], fill=ORANGE, anchor="mm")
        d.text((W // 2, 420), "A programming language for robotics and engineering", font=F["sub"], fill=DIM, anchor="mm")
    hold(card(title), 3)

    said = checked(work)
    errors = [l for l in said.splitlines() if l.startswith("error[")]
    code = JOINT.rstrip("\n").split("\n")

    def units(shown_errors):
        def draw(d, img):
            d.text((60, 50), "Units are checked as you type", font=F["cap"], fill=FG)
            d.rounded_rectangle((50, 110, W - 50, 110 + 30 * len(code) + 30), radius=10, fill=CODE_BG)
            for i, line in enumerate(code):
                bad = (shown_errors >= 1 and "stored" in line) or (shown_errors >= 2 and "2 s" in line)
                d.text((80, 128 + 30 * i), line, font=F["codeb"] if bad else F["code"], fill=RED if bad else FG)
            y = 110 + 30 * len(code) + 60
            for e in errors[:shown_errors]:
                for part in __import__("textwrap").wrap(e, 92, subsequent_indent="    "):
                    d.text((60, y), part, font=F["code"], fill=RED)
                    y += 30
                y += 14
        return card(draw)
    hold(units(0), 1.5)
    hold(units(1), 2)
    hold(units(2), 3)

    def caption_card(text, sub):
        def draw(d, img):
            d.text((W // 2, 330), text, font=F["title"], fill=FG, anchor="mm")
            d.text((W // 2, 400), sub, font=F["sub"], fill=DIM, anchor="mm")
        return card(draw)
    frames.extend(clip(out / "forearm.mp4", "Change one number: the CAD part, its mass and its checks follow", F))
    frames.extend(clip(out / "spider_walk.mp4", "A hexapod's gait, checked at every step, then walked in MuJoCo", F))

    def end(d, img):
        d.text((W // 2, 190), "Get Veyra", font=F["title"], fill=FG, anchor="mm")
        lines = [("Windows", "irm https://raw.githubusercontent.com/George-Conlan/Veyra/master/install.ps1 | iex"),
                 ("macOS, Linux", "curl -fsSL https://raw.githubusercontent.com/George-Conlan/Veyra/master/install.sh | sh"),
                 ("VS Code", "search the Extensions panel for \"Veyra Language\"")]
        y = 290
        for label, text in lines:
            d.text((120, y), label, font=F["cap"], fill=ORANGE)
            d.text((120, y + 40), text, font=F["code"] if label != "VS Code" else F["sub"], fill=FG)
            y += 110
        d.text((W // 2, 650), "github.com/George-Conlan/Veyra", font=F["sub"], fill=DIM, anchor="mm")
    hold(card(end), 5)

    path = out / "veyra_overview.mp4"
    imageio.mimwrite(str(path), [np.asarray(f) for f in frames], fps=FPS, quality=8, macro_block_size=8)
    print(f"{path}: {len(frames) / FPS:.1f} s, {path.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
