# Photo-to-Motion: 5-second devotional clips

This add-on workflow turns still devotional photos into individual moving clips using **Wan 2.2 5B image-to-video** through fal.ai. It is separate from the existing H3 character-replacement pipeline: H3 motion transfer requires a source video and must not be presented as still-image animation.

## Target brief

- Input: ordered still images, one clip per image.
- Output: each image becomes its own 5-second MP4.
- Model: `fal-ai/wan/v2.2-5b/image-to-video`.
- Generation: 120 frames at 24 fps, portrait 9:16, 720p; output is normalized to 720×1280 H.264 MP4.
- Preserve the person's identity, face, clothes, body proportions and tattoo details from the source image.
- For the current devotional set: ordinary natural build (not exaggerated/bodybuilder proportions); blue sleeveless top and yellow dhoti with red-and-white border when those garments are present in the chosen source image.
- Respect the image's devotional scene: subtle human movement, gentle blinking and breathing, natural cloth movement, soft lamp flames, flower petals or water movement only where appropriate.
- Keep the deities' iconography and faces stable; no morphing, extra limbs, changing hands/feet, or invented gestures.
- No audio; the generated clips are silent.

## Recommended motion treatment

Use a restrained 5-second shot: maintain the source pose, add subtle breathing/blinking and small natural motion, and use a very slow stable camera push-in. Avoid major pose changes because short image-to-video models can distort faces and hands during large movement.

## Input folder and naming

Put source stills in `input/images/` and name them in numeric order, for example `001.jpg`, `002.jpg`, `003.png`. Supported: JPG, JPEG, PNG, WEBP. Keep untouched originals.

## GitHub Actions setup

1. Add a fal.ai API key as a GitHub Actions secret named `FAL_KEY` (Repository Settings → Secrets and variables → Actions).
2. Upload the devotional source photos to `input/images/` in numeric order. Keep the repository private because these are personal photos.
3. Open Actions → **Photo to 5-second devotional clips** → Run workflow.
4. When the job finishes, download the artifact named `wan-2-2-devotional-5-second-clips`. It contains one MP4 per input image.

The optional repository variable `FAL_MODEL` defaults to `fal-ai/wan/v2.2-5b/image-to-video`. The renderer trims and validates every result to 5.00 seconds and exports portrait 720×1280 H.264 MP4 files. A failed provider request stops the job rather than silently producing a still-image slideshow.

## Validation

The workflow checks each output's duration with ffprobe (4.95–5.05 seconds). Review the clips for face stability, natural body proportions, clothing continuity, respectful deity iconography, hand integrity, flicker and camera stability before publishing.

## Important status

The Wan 2.2 workflow code is committed, but videos are not yet rendered. Rendering still requires the private `FAL_KEY` secret and the source photos in `input/images/`.
