# short-render-github

Render Short three.js (1080×1920, 60fps) lewat **GitHub Actions**,
tanpa GPU. Repo **publik** = menit Actions gratis tanpa batas di
runner standar; repo private kena kuota menit bulanan.

## Isi

- `.github/workflows/render.yml` — workflow **Render Short**:
  6 job chunk render frame paralel (Chromium headless, WebGL
  SwiftShader), lalu 1 job gabung encode libx264 + AAC dan upload
  artifact mp4 final.
- `render_github.py` — renderer-nya (adaptasi `colab_render.py`
  paket Short, tanpa syarat Tesla/NVENC). Durasi dibaca dari
  `audio.wav` paket.
- `packages/` — paket Short siap render, satu `.zip` per Short
  (berisi `scene.html`, `audio.wav`, `captions.json`, `three/`).
  Sudah ada contoh: `packages/kotak-pos.zip`.

## Cara pakai

1. Push folder ini ke repo GitHub **publik**.
2. Taruh paket Short baru sebagai `packages/<nama>.zip`, commit, push.
   (Catatan: repo publik berarti isi paket — scene, audio, narasi —
   bisa dilihat siapa pun.)
3. Tab **Actions → Render Short → Run workflow**, isi `package`
   dengan nama paket tanpa `.zip` (mis. `kotak-pos`).
4. Setelah selesai, download artifact `<nama>-final` berisi
   `<nama>-final.mp4` (tersimpan 14 hari).

## Uji lokal

```bash
pip install playwright
python -m playwright install --with-deps chromium
sudo apt install ffmpeg

python render_github.py packages/kotak-pos.zip --benchmark
python render_github.py packages/kotak-pos.zip --chunk 0 --chunks 6
python render_github.py packages/kotak-pos.zip --finish --out hasil.mp4
# atau semua sekaligus:
python render_github.py packages/kotak-pos.zip --out hasil.mp4
```

Frame tersimpan di `frames/` dan render **resume per frame**
(frame yang sudah ada dilewati).
