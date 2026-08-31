#!/usr/bin/env python3
"""Generate the hero background loop for the landing page.

The asset is synthesised here rather than sourced, so the repository owns it
outright. Output is a dark, low-contrast ledger texture: two drifting layers of
rules and right-aligned amount bars, meant to read as depth behind the hero
copy and nothing more.

    pip install pillow imageio-ffmpeg
    python3 site/tools/make_hero_video.py

Writes site/public/hero-loop.{mp4,webm} and site/public/hero-poster.jpg.
"""
from __future__ import annotations

import math
import pathlib
import random
import subprocess

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFilter

W, H = 1600, 900
FPS, DURATION = 24, 16
FRAMES = FPS * DURATION

# Layer geometry. Each layer drifts an exact whole number of its own pattern
# period over the loop, which is what makes the loop seamless.
L1 = dict(spacing=44, period=11, cycles=1, bar_h=3, alpha=(24, 56))
L2 = dict(spacing=88, period=5, cycles=2, bar_h=5, alpha=(34, 68))

INK = (150, 180, 205)
ACCENT = (140, 100, 235)
COLUMNS = [(60 + j * 152, 116) for j in range(10)]

OUT = pathlib.Path(__file__).resolve().parent.parent / "public"


def row_patterns(layer: dict, seed: int) -> list[list[tuple[int, int, int, bool]]]:
    """Per-row cell layout: (x, width, alpha, is_accent), repeating every `period`."""
    rng = random.Random(seed)
    lo, hi = layer["alpha"]
    patterns = []
    for i in range(layer["period"]):
        cells = []
        for cx, cw in COLUMNS:
            if rng.random() > (0.45 if layer is L1 else 0.28):
                continue
            width = int(cw * rng.uniform(0.28, 0.92))
            cells.append((cx + cw - width, width, rng.randint(lo, hi), False))
        if cells and rng.random() < 0.22:  # a sparse accent-tinted cell
            k = rng.randrange(len(cells))
            x, width, alpha, _ = cells[k]
            cells[k] = (x, width, alpha, True)
        patterns.append(cells)
    return patterns


def vertical_gradient(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGB", (1, H))
    px = img.load()
    for y in range(H):
        t = y / (H - 1)
        px[0, y] = tuple(round(a + (b - a) * t) for a, b in zip(top, bottom))
    return img.resize((W, H))


def radial_mask(size: tuple[int, int], cx: float, cy: float, rx: float, ry: float,
                invert: bool = False) -> Image.Image:
    """Soft radial falloff as an L-mode mask, built small and scaled up."""
    sw, sh = 200, 113
    m = Image.new("L", (sw, sh), 0)
    px = m.load()
    for y in range(sh):
        for x in range(sw):
            dx = (x / sw - cx) / rx
            dy = (y / sh - cy) / ry
            d = min(1.0, math.hypot(dx, dy))
            v = (1.0 - d) ** 2
            px[x, y] = round(255 * (1.0 - v if invert else v))
    return m.resize(size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(12))


def build_base() -> Image.Image:
    base = vertical_gradient((16, 27, 39), (33, 54, 73))

    glow = Image.new("RGB", (W, H), (60, 38, 120))
    base = Image.composite(glow, base, radial_mask((W, H), 0.72, 0.28, 0.62, 0.75).point(
        lambda v: int(v * 0.20)))

    rules = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(rules)
    for cx, cw in COLUMNS:
        d.line([(cx - 18, 0), (cx - 18, H)], fill=(*INK, 18), width=1)
    return Image.alpha_composite(base.convert("RGBA"), rules)


def draw_layer(layer: dict, patterns, t: float) -> Image.Image:
    sp, period = layer["spacing"], layer["period"]
    drift = (t * layer["cycles"] * period * sp) % (period * sp)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    pulse = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(2 * math.pi * t))
    k0 = -2
    k1 = int(H / sp) + 3
    for k in range(k0, k1):
        y = round(k * sp - drift)
        if y < -8 or y > H + 8:
            continue
        idx = k % period
        d.line([(40, y), (W - 40, y)], fill=(*INK, 17 if layer is L1 else 23), width=1)
        for x, width, alpha, accent in patterns[idx]:
            if accent:
                d.rectangle([x, y - layer["bar_h"], x + width, y - 1],
                            fill=(*ACCENT, round(alpha * 2.1 * pulse)))
            else:
                d.rectangle([x, y - layer["bar_h"], x + width, y - 1], fill=(*INK, alpha))
    return ov


def draw_sweep(t: float) -> Image.Image:
    """A very faint highlight crossing the frame once per loop."""
    cx = -0.8 + 2.6 * t
    mask = radial_mask((W, H), cx, 0.5, 0.34, 1.5).point(lambda v: int(v * 0.10))
    sweep = Image.new("RGBA", (W, H), (170, 200, 225, 255))
    sweep.putalpha(mask)
    return sweep


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = build_base()
    p1, p2 = row_patterns(L1, 4021), row_patterns(L2, 8842)
    vignette = Image.new("RGBA", (W, H), (4, 8, 12, 255))
    vignette.putalpha(radial_mask((W, H), 0.5, 0.5, 0.78, 0.86, invert=True).point(
        lambda v: int(v * 0.70)))

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    common = [ffmpeg, "-y", "-loglevel", "error",
              "-f", "rawvideo", "-pixel_format", "rgb24",
              "-video_size", f"{W}x{H}", "-framerate", str(FPS), "-i", "-", "-an"]
    procs = [
        subprocess.Popen(common + [
            "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-crf", "30", "-preset", "slower", "-g", str(FPS * 2),
            "-movflags", "+faststart", str(OUT / "hero-loop.mp4")], stdin=subprocess.PIPE),
        subprocess.Popen(common + [
            "-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p", "-b:v", "0", "-crf", "40",
            "-deadline", "good", "-cpu-used", "3", "-row-mt", "1", "-g", str(FPS * 2),
            str(OUT / "hero-loop.webm")], stdin=subprocess.PIPE),
    ]

    for i in range(FRAMES):
        t = i / FRAMES
        frame = base.copy()
        frame = Image.alpha_composite(frame, draw_layer(L1, p1, t))
        frame = Image.alpha_composite(frame, draw_layer(L2, p2, t))
        frame = Image.alpha_composite(frame, draw_sweep(t))
        frame = Image.alpha_composite(frame, vignette).convert("RGB")
        # A touch of grain; dark gradients band badly without it.
        grain = Image.effect_noise((W // 4, H // 4), 26).resize((W, H), Image.BILINEAR)
        frame = Image.blend(frame, Image.merge("RGB", (grain, grain, grain)), 0.028)
        if i == 0:
            frame.save(OUT / "hero-poster.jpg", quality=84, optimize=True, progressive=True)
        raw = frame.tobytes()
        for proc in procs:
            proc.stdin.write(raw)
        if i % 48 == 0:
            print(f"  frame {i}/{FRAMES}")

    for proc in procs:
        proc.stdin.close()
    for proc in procs:
        proc.wait()
    print("wrote hero-loop.mp4, hero-loop.webm and hero-poster.jpg into", OUT)


if __name__ == "__main__":
    main()
