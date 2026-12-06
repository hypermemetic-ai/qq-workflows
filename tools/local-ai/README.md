# Media toolkit

These tools are available for experiments. Choose the one that fits the material. The launchers on the Linux workstation are in the user's local bin directory.

| Task | Tool | What the trial established |
| --- | --- | --- |
| Separate visible foreground from a background | [BEN3](https://github.com/PramaLLC/BEN3) | The public generator writes a transparent image and a source-sized alpha matte. On six game frames its combined silhouette overlapped the engine mask by 90–98% IoU below the HUD. For captured footage without render layers this is a useful starting matte. The output has no actor IDs. |
| Redraw a raster element for editing | [Unlimited-SVG](https://github.com/baidu/Unlimited-SVG) | The installed CPU runner generated separate editable groups for two simple colored shapes. Editing one fill preserved the other. Complex art and type need a source comparison. |
| Construct a panorama from overlapping photos | [AnyStitch](https://github.com/cecret3350/AnyStitch) | Candidate for photos taken from different positions. Two crops from an existing panorama reassembled pixel-for-pixel by ordinary registration. On the authors’ two-photo mural example, OpenCV cut off the front of the dark SUV. The published v1 result shows a continuous car. Local full generation remains unverified. The stock generator exceeds the 22.5 GiB available on the P40. DA3 and the FLUX 9B weights carry non-commercial terms. [DA3 model](https://huggingface.co/depth-anything/DA3NESTED-GIANT-LARGE) · [FLUX terms](https://help.bfl.ai/articles/7108141705-can-i-run-or-fine-tune-flux-2-klein-locally) |
| Author game Foley and separate effects into stems | [Seed Audio 1.5 on fal](https://fal.ai/seed-audio-1.5) | Hosted option. fal explicitly permits commercial projects made with its API outputs. Text generation is $0.15 per minute and separation $0.05 per minute as checked 2026-12-05. Audition the trimmed effect against the existing cue in the same replay at matched loudness. [API](https://fal.ai/models/bytedance/seed-audio-1.5/text-to-audio/api) · [Terms](https://fal.ai/legal/terms-of-service) |

## Installed commands

```sh
ben3 frame.png foreground.png --mask alpha.png
ben3 input.mp4 foreground.webm
unlimited-svg input.png redraw.svg
```

BEN3 produces soft alpha at the source resolution. For a pose fitter that treats every nonzero pixel as foreground, threshold the matte and confirm that it contains the intended actor. Two fighters in contact can share the same foreground region. The commercial BEN3 service adds a proprietary fusion stage. Its published fusion scores describe that version.

Unlimited-SVG uses the Q8 conversion and matching F16 visual projector. Its runtime redraws inputs on a square canvas and can introduce margins. Keep the original for registration and for checking shape, lettering and colors. A run that reaches the token limit before completing the SVG leaves the destination untouched. [Conversion and runtime details](https://huggingface.co/markldn/Unlimited-SVG-GGUF)

## Reproducing the Linux CPU installation

From this directory, run `./install-linux.sh ben3` or `./install-linux.sh unlimited-svg` under the workstation's ordinary job launcher. Each install keeps model files under `~/tmp/ai-toolkit`, copies the entry point into the installation and puts its command in `~/.local/bin`. Inference reads the local copies and needs no model-service account. The published installers target x86-64 Linux with Python 3.13. Video output uses ffmpeg with libvpx-vp9.
