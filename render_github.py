#!/usr/bin/env python3
"""
Render Short (scene.html three.js) tanpa GPU — untuk GitHub Actions
ubuntu-latest (WebGL SwiftShader) dan uji lokal.

Adaptasi colab_render.py paket Short kita, tanpa syarat Tesla/NVENC:
  - paket = folder atau .zip berisi scene.html, audio.wav, three/
  - durasi dibaca dari audio.wav (ffprobe), 60fps, 1080x1920
  - frame dirender Playwright/Chromium headless, resume per frame
  - encode libx264 + AAC, verifikasi ffprobe

Contoh:
  python render_github.py packages/kotak-pos.zip --benchmark
  python render_github.py packages/kotak-pos.zip --chunk 0 --chunks 20
  python render_github.py packages/kotak-pos.zip --finish --out hasil.mp4
  python render_github.py packages/kotak-pos.zip            # semua + encode
"""
import argparse
import math
import os
import shutil
import statistics
import subprocess
import sys
import time
import zipfile

FPS = 60
WIDTH, HEIGHT = 1080, 1920

CHROMIUM_ARGS = [
    "--no-sandbox",
    "--allow-file-access-from-files",   # three.js lokal via file://
    "--use-gl=angle",
    "--use-angle=swiftshader",          # WebGL software (tanpa GPU)
    "--enable-unsafe-swiftshader",      # Chrome baru mewajibkan ini
    "--ignore-gpu-blocklist",
    "--disable-dev-shm-usage",
]

RENDERER_JS = """() => {
  const c = document.createElement('canvas');
  const gl = c.getContext('webgl2') || c.getContext('webgl');
  if (!gl) return null;
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown';
}"""


def run(cmd, **kw):
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, **kw)


def prepare_package(pkg, workdir):
    """Kembalikan folder paket (ekstrak zip bila perlu)."""
    if os.path.isdir(pkg):
        return os.path.abspath(pkg)
    if pkg.endswith(".zip") and os.path.isfile(pkg):
        dest = os.path.join(workdir, "package")
        if not os.path.exists(os.path.join(dest, "scene.html")):
            os.makedirs(dest, exist_ok=True)
            with zipfile.ZipFile(pkg) as z:
                z.extractall(dest)
        # zip kadang membungkus satu folder di dalamnya
        if not os.path.exists(os.path.join(dest, "scene.html")):
            for name in os.listdir(dest):
                sub = os.path.join(dest, name)
                if os.path.isdir(sub) and os.path.exists(
                        os.path.join(sub, "scene.html")):
                    return os.path.abspath(sub)
        return os.path.abspath(dest)
    raise SystemExit(f"Paket tidak ditemukan: {pkg}")


def audio_duration(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise SystemExit(f"ffprobe gagal membaca {path}: {r.stderr[-500:]}")
    return float(r.stdout.strip())


def render_frames(pkg_dir, frames_dir, duration, mode, chunk, chunks,
                  bench_n=30):
    from playwright.sync_api import sync_playwright

    total = math.ceil(duration * FPS)
    if mode == "benchmark":
        todo = [int(i * (total - 1) / (bench_n - 1)) for i in range(bench_n)]
    elif mode == "chunk":
        per = math.ceil(total / chunks)
        lo = chunk * per
        todo = list(range(lo, min(lo + per, total)))
    else:
        todo = list(range(total))
    os.makedirs(frames_dir, exist_ok=True)
    todo = [i for i in todo if not os.path.exists(
        os.path.join(frames_dir, f"frame-{i:05d}.jpg"))]
    print(f"Mode {mode}: {len(todo)} frame perlu dirender dari total "
          f"{total} ({duration:.2f} dtk x {FPS}fps), resume aktif.",
          flush=True)
    if not todo:
        return total

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=CHROMIUM_ARGS)
        try:
            page = browser.new_page(
                viewport={"width": WIDTH, "height": HEIGHT},
                device_scale_factor=1)
            page.on("pageerror", lambda e: print(f"[pageerror] {e}",
                                                 flush=True))
            from pathlib import Path
            page.goto(Path(pkg_dir, "scene.html").resolve().as_uri())
            page.wait_for_function("window.__ready === true", timeout=120000)
            print(f"WebGL renderer: {page.evaluate(RENDERER_JS)}",
                  flush=True)
            times = []
            for n, i in enumerate(todo):
                t0 = time.time()
                page.evaluate("(t) => window.renderFrame(t)", i / FPS)
                page.screenshot(
                    path=os.path.join(frames_dir, f"frame-{i:05d}.jpg"),
                    type="jpeg", quality=92)
                times.append(time.time() - t0)
                if n % 100 == 0 or n == len(todo) - 1:
                    med = statistics.median(times)
                    print(f"frame {i}/{total} ({n+1}/{len(todo)}), median "
                          f"{med:.3f} dtk/frame, ETA sisa "
                          f"{med*(len(todo)-n-1)/60:.1f} menit", flush=True)
            med = statistics.median(times)
            print(f"BENCHMARK median {med:.3f} dtk/frame; estimasi "
                  f"{total} frame 1 job = {med*total/60:.1f} menit; "
                  f"20 chunk paralel ~{med*total/20/60:.1f} menit.",
                  flush=True)
        finally:
            browser.close()
    return total


def encode(pkg_dir, frames_dir, duration, out):
    total = math.ceil(duration * FPS)
    have = len([f for f in os.listdir(frames_dir)
                if f.startswith("frame-") and f.endswith(".jpg")]) \
        if os.path.isdir(frames_dir) else 0
    if have < total:
        raise SystemExit(f"Frame baru {have}/{total}. "
                         "Render chunk yang kurang dulu.")
    audio = os.path.join(pkg_dir, "audio.wav")
    cmd = ["ffmpeg", "-y", "-framerate", str(FPS),
           "-i", os.path.join(frames_dir, "frame-%05d.jpg"),
           "-i", audio, "-map", "0:v:0", "-map", "1:a:0",
           "-c:v", "libx264", "-preset", "medium", "-crf", "19",
           "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "192k", "-shortest", out]
    r = run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-1500:], flush=True)
        raise SystemExit("Encode libx264 gagal.")
    probe = run(["ffprobe", "-v", "error", "-show_entries",
                 "stream=width,height,r_frame_rate,codec_name:format=duration",
                 "-of", "default=noprint_wrappers=1", out],
                capture_output=True, text=True)
    print(probe.stdout, flush=True)
    ok = (f"width={WIDTH}" in probe.stdout
          and f"height={HEIGHT}" in probe.stdout
          and f"r_frame_rate={FPS}/1" in probe.stdout)
    dur = None
    for line in probe.stdout.splitlines():
        if line.startswith("duration="):
            dur = float(line.split("=", 1)[1])
    if not ok or dur is None or abs(dur - duration) > 0.5:
        raise SystemExit(f"Verifikasi ffprobe gagal (durasi {dur} vs "
                         f"audio {duration:.2f}):\n{probe.stdout}")
    print(f"Hasil: {out} ({os.path.getsize(out)/1e6:.1f} MB, "
          f"{dur:.2f} dtk, {WIDTH}x{HEIGHT}, {FPS}fps)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("package", help="folder paket atau file .zip")
    ap.add_argument("--benchmark", action="store_true",
                    help="render 30 frame tersebar, laporkan median + ETA")
    ap.add_argument("--bench-frames", type=int, default=30)
    ap.add_argument("--chunk", type=int, default=None,
                    help="render chunk ke-N saja")
    ap.add_argument("--chunks", type=int, default=20,
                    help="total chunk (default 20)")
    ap.add_argument("--finish", action="store_true",
                    help="encode saja dari frame yang sudah ada")
    ap.add_argument("--frames-dir", default="frames")
    ap.add_argument("--workdir", default=".render-work")
    ap.add_argument("--out", default="hasil.mp4")
    ap.add_argument("--duration", type=float, default=None,
                    help="override durasi detik (default: dari audio.wav)")
    args = ap.parse_args()

    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise SystemExit("ffmpeg/ffprobe tidak ditemukan.")
    pkg_dir = prepare_package(args.package, args.workdir)
    for need in ("scene.html", "audio.wav"):
        if not os.path.exists(os.path.join(pkg_dir, need)):
            raise SystemExit(f"Paket tidak lengkap: {need} tidak ada "
                             f"di {pkg_dir}")
    duration = args.duration or audio_duration(
        os.path.join(pkg_dir, "audio.wav"))
    print(f"Paket: {pkg_dir} | durasi {duration:.3f} dtk | "
          f"{math.ceil(duration*FPS)} frame", flush=True)

    if args.finish:
        encode(pkg_dir, args.frames_dir, duration, args.out)
    elif args.benchmark:
        render_frames(pkg_dir, args.frames_dir, duration, "benchmark",
                      None, args.chunks, bench_n=args.bench_frames)
    elif args.chunk is not None:
        render_frames(pkg_dir, args.frames_dir, duration, "chunk",
                      args.chunk, args.chunks)
    else:
        render_frames(pkg_dir, args.frames_dir, duration, "all",
                      None, args.chunks)
        encode(pkg_dir, args.frames_dir, duration, args.out)


if __name__ == "__main__":
    main()
