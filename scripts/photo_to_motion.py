#!/usr/bin/env python3
"""Generate one 5-second image-to-video MP4 per image using Wan 2.2 5B on fal.ai.

Required environment:
  FAL_KEY          fal.ai API key
Optional:
  FAL_MODEL        defaults to fal-ai/wan/v2.2-5b/image-to-video
  INPUT_DIR        defaults to input/images
  OUTPUT_DIR       defaults to output/clips
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

import fal_client

MODEL = os.getenv("FAL_MODEL", "fal-ai/wan/v2.2-5b/image-to-video")
INPUT_DIR = Path(os.getenv("INPUT_DIR", "input/images"))
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "output/clips"))
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

PROMPT = (
    "Animate this exact devotional photograph as a realistic, respectful five-second shot. "
    "Preserve the person's exact identity, face, natural ordinary body proportions, hairstyle, facial hair, "
    "tattoos, clothing and pose. Do not make the person muscular, bulky or bodybuilder-like. "
    "Where visible, preserve the blue sleeveless top and yellow dhoti with its red-and-white border. "
    "Use subtle natural motion only: gentle breathing, one natural blink, slight head or hand micro-movement, "
    "soft cloth movement, and a very slow stable camera push-in. Keep all people and deities recognisable "
    "and respectful. Preserve the original devotional action and composition. "
    "No morphing, extra fingers or limbs, altered faces, new objects, scene changes, text, logos, "
    "or dramatic body movement."
)

NEGATIVE_PROMPT = (
    "face distortion, identity change, body deformation, exaggerated muscles, bodybuilder physique, "
    "extra fingers, extra limbs, duplicated people, deity iconography changes, warped hands, flicker, "
    "camera shake, scene transition, text, watermark"
)

def natural_key(path: Path):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", path.name)]

def run_ffmpeg(source: Path, destination: Path):
    cmd = [
        "ffmpeg", "-y", "-i", str(source),
        "-t", "5", "-vf", "fps=24,scale=720:1280:force_original_aspect_ratio=decrease,"
        "pad=720:1280:(ow-iw)/2:(oh-ih)/2",
        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(destination)
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(destination)],
        check=True, capture_output=True, text=True
    )
    duration = float(probe.stdout.strip())
    if not 4.95 <= duration <= 5.05:
        raise RuntimeError(f"{destination} duration is {duration:.3f}s, expected 5.00s")

def main():
    if not os.getenv("FAL_KEY"):
        raise SystemExit("Missing FAL_KEY secret. Add it in GitHub repository Settings > Secrets and variables > Actions.")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise SystemExit("ffmpeg and ffprobe are required.")
    if not INPUT_DIR.exists():
        raise SystemExit(f"Input folder {INPUT_DIR} does not exist. Add source images first.")
    images = sorted((p for p in INPUT_DIR.iterdir()
                     if p.is_file() and p.suffix.lower() in EXTENSIONS), key=natural_key)
    if not images:
        raise SystemExit(f"No images found in {INPUT_DIR}. Add numbered JPG/PNG/WEBP files first.")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for index, image in enumerate(images, start=1):
        target = OUTPUT_DIR / f"{index:03d}.mp4"
        print(f"[{index}/{len(images)}] Animating {image.name} with {MODEL}")
        uploaded_url = fal_client.upload_file(str(image))
        result = fal_client.subscribe(
            MODEL,
            arguments={
                "image_url": uploaded_url,
                "prompt": PROMPT,
                "negative_prompt": NEGATIVE_PROMPT,
                "num_frames": 120,
                "frames_per_second": 24,
                "resolution": "720p",
                "aspect_ratio": "9:16",
                "enable_safety_checker": True,
                "enable_output_safety_checker": True,
            },
            with_logs=True,
        )
        video_url = (result.get("video") or {}).get("url")
        if not video_url:
            raise RuntimeError(f"Provider returned no video URL for {image.name}: {result}")
        raw = OUTPUT_DIR / f"{index:03d}.provider.mp4"
        urllib.request.urlretrieve(video_url, raw)
        try:
            run_ffmpeg(raw, target)
        finally:
            raw.unlink(missing_ok=True)
        print(f"Saved {target} (5 seconds, 720x1280)")

    print(f"Done: {len(images)} separate 5-second clips in {OUTPUT_DIR}")

if __name__ == "__main__":
    main()
