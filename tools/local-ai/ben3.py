"""Extract a foreground and its alpha matte with the local BEN3 generator."""
import argparse
import importlib.util
import os
from pathlib import Path



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path, help="RGBA PNG, or transparent WebM for a video")
    parser.add_argument("--mask", type=Path, help="also save the source-size grayscale alpha PNG")
    args = parser.parse_args()
    video = args.output.suffix.lower() == ".webm"
    if not video and args.output.suffix.lower() != ".png":
        parser.error("choose a .png image or .webm video output")
    if args.mask and (video or args.mask.suffix.lower() != ".png"):
        parser.error("--mask is a grayscale PNG for a still image")
    paths = [p.resolve() for p in (args.source, args.output, args.mask) if p]
    if len(set(paths)) != len(paths):
        parser.error("source, foreground and mask need distinct paths")

    from PIL import Image
    import torch

    root = Path(os.getenv("BEN3_HOME", Path.home() / "tmp/ai-toolkit/ben3"))
    spec = importlib.util.spec_from_file_location("ben3_release", root / "ben3.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    torch.set_num_threads(min(4, len(os.sched_getaffinity(0))))
    model = module.BEN3(str(root / "ben3.pth"), device="cuda" if os.environ.get("SLOT_GPU_CARD") == "P40" else "cpu", use_fp16=False)
    print("BEN3 on", next(model.model.parameters()).device, flush=True)
    if video:
        model.segment_video(args.source, output_path=args.output, batch=1, webm=True)
        return
    with Image.open(args.source) as source:
        foreground, mask = model.inference(source)
    foreground.save(args.output)
    if args.mask:
        mask.save(args.mask)


if __name__ == "__main__":
    main()
