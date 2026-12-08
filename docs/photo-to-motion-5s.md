# Photo-to-Motion: 5-second devotional clips

This add-on workflow is for turning still devotional photos into individual short moving clips. It is separate from the existing H3 character-replacement pipeline: H3 motion transfer requires a source video and must not be presented as still-image animation.

## Target brief

- Input: ordered still images, one clip per image.
- Output: each image becomes its own exactly 5-second MP4, then optionally concatenate clips in numeric order.
- Preserve the person’s identity, face, clothes, body proportions and tattoo details from the source image.
- For the current devotional set: ordinary natural build (not exaggerated/bodybuilder proportions); blue sleeveless top and yellow dhoti with red-and-white border when those garments are present in the chosen source image.
- Respect the image's devotional scene: subtle human movement, gentle blinking and breathing, natural cloth movement, soft lamp flames, flower petals or water movement only where appropriate.
- Keep the deities’ iconography and faces stable; no morphing, extra limbs, changing hands/feet, or invented gestures.
- No audio unless separately requested.

## Recommended motion treatment

Use a restrained 5-second shot:
1. 0.0–1.0 s: establish the original composition; very slow camera push-in.
2. 1.0–3.8 s: subtle breathing/blinking and small natural motion; preserve the pose and devotional action.
3. 3.8–5.0 s: settle into a stable devotional frame with a gentle camera drift.

Avoid making the subject muscular or bodybuilder-like. Avoid major pose changes because short image-to-video models can distort faces and hands during large movement.

## Input folder and naming

Put source stills in `input/images/` and name them `001.jpg`, `002.jpg`, `003.png`, etc. Supported: JPG, JPEG, PNG, WEBP. Numeric filename order is the clip order. Keep the untouched originals.

## Provider adapter contract

Image-to-video generation is provider-specific. Add a provider adapter only after choosing and configuring a supported image-to-video API. The adapter must:
- accept one image and a 5-second duration;
- request image-to-video mode, not text-to-video;
- pass the preservation prompt above;
- poll until complete and download the rendered result;
- verify the resulting file duration with ffprobe (target 5.00 s; tolerate at most one frame of encoder/container rounding);
- save to `output/clips/001.mp4`, etc.

Do not hard-code API keys. Read credentials from environment variables or the provider's secret manager. Never commit API keys, private image URLs, or personal photos to the repository.

## FFmpeg validation and assembly

After each provider result is downloaded:
```bash
ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 output/clips/001.mp4
```

Optional concatenation (all clips must have matching codec, frame rate, dimensions and pixel format):
```bash
printf "file '%s'\n" output/clips/*.mp4 > output/concat.txt
ffmpeg -f concat -safe 0 -i output/concat.txt -c copy output/devotional_reel.mp4
```

If streams do not match, re-encode to a common H.264/AAC MP4 profile before concatenation. Keep each individual 5-second clip even when a combined reel is also made.

## Acceptance checklist

- [ ] One separate MP4 per still image.
- [ ] Each clip is 5 seconds (within one frame).
- [ ] The face and identity remain recognisable and stable.
- [ ] No bodybuilder exaggeration; body proportions match the still.
- [ ] Clothes and tattoo stay consistent with the still.
- [ ] Motion is subtle, realistic and devotional; no unintended camera shake.
- [ ] Deity forms and religious iconography remain respectful and stable.
- [ ] No flicker, warping, extra fingers/limbs, or abrupt scene changes.
- [ ] Individual clips play; optional joined reel follows numeric order.
- [ ] No API secrets or personal media are committed.

## Important status

This document specifies the workflow and acceptance criteria. It does not claim that videos have been rendered. Generation requires a configured image-to-video provider and the source images to be available to that runtime.


## Run it from GitHub Actions

The repository now includes an executable batch renderer:
- `scripts/photo_to_motion.py`
- `requirements-photo-to-motion.txt`
- `.github/workflows/photo-to-motion.yml`

Setup once:
1. Add a fal.ai API key as a GitHub Actions secret named `FAL_KEY` (Repository Settings → Secrets and variables → Actions).
2. Add the devotional source photos to `input/images/` in numeric order (for example `001.jpg`, `002.jpg`). Keep the repository private because these are personal photos.
3. Open the Actions tab, select **Photo to 5-second devotional clips**, and choose **Run workflow**.
4. When the job finishes, download the `devotional-5-second-clips` artifact. It contains one 5-second MP4 per input image.

Optional repository variable `FAL_MODEL` can override the default image-to-video endpoint. The renderer trims and validates every downloaded result to 5.00 seconds and exports vertical 1080×1920 H.264 MP4 files. A failed provider request stops the job rather than silently producing a still-image slideshow.

The GitHub workflow is committed but has not been run: the private source photos and `FAL_KEY` secret are not present in this repository session.
