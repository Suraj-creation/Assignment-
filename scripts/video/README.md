# Demo video

Rebuilds `docs/demo.mp4` from real runs of the app.

1. `capture.js` drives the console through the 8 test cases and a full day, and saves screenshots plus the stored data.
2. `build.py` synthesises the voices, lays out the timeline from that data and mixes the soundtrack.
3. HyperFrames renders `composition.html` to video, and FFmpeg adds the sound.

The calls are simulated on mock data and the voices are synthesised. What the app says and saves is real output; in replay mode its model answers are recorded `gpt-4.1-mini` output. Some long agent lines are heard in part, with the whole line on screen.

## Needs

- The app on port 8000 (`LLM_MODE=replay` is enough), `psql` and `mongosh`
- Node 22 or newer, FFmpeg on `PATH`, [uv](https://docs.astral.sh/uv/)
- `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the [kokoro-onnx model files](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0)
- Music (optional): volume 1 from [brag's bundled tracks](https://github.com/latent-spaces/brag/tree/main/skills/brag/assets/music), by Sascha Ende ([ende.app](https://ende.app/en)), CC BY 4.0. The end card credits it.

## Run

From the repository root, in PowerShell:

```powershell
npm install --no-save hyperframes@0.10.77 gsap@3 playwright@1
npx playwright install chromium
$env:OPS_PASSWORD = "<the OPS_PASSWORD from .env>"
node scripts/video/capture.js video-work
uv run --no-project --python 3.12 --with kokoro-onnx --with soundfile python scripts/video/build.py video-work <kokoro folder> node_modules/gsap/dist/gsap.min.js <music.mp3>
npx hyperframes render video-work/composition --output video-work/silent.mp4 --fps 30
ffmpeg -y -i video-work/silent.mp4 -i video-work/soundtrack.wav -map 0:v -map 1:a -c:v libx264 -crf 22 -pix_fmt yuv420p -af loudnorm=I=-16:TP=-1.5:LRA=11 -ar 48000 -c:a aac -b:a 160k -movflags +faststart -shortest docs/demo.mp4
```
