"""Redraw a raster image using the locally installed Unlimited-SVG GGUF."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--max-tokens", type=int, default=12000)
    args = parser.parse_args()
    if not 1 <= args.max_tokens <= 30000:
        parser.error("choose a token limit from 1 through 30000")
    if args.source.resolve() == args.output.resolve() or args.output.suffix.lower() != ".svg":
        parser.error("choose a separate .svg output file")
    root = Path(os.getenv("UNLIMITED_SVG_HOME", Path.home() / "tmp/ai-toolkit/unlimited-svg"))
    cli = root / "runtime" / "llama-mtmd-cli"
    threads = str(min(6, len(os.sched_getaffinity(0))))
    cmd = [cli, "-m", root / "Unlimited-SVG-Q8_0.gguf", "--mmproj", root / "mmproj-Unlimited-SVG-F16.gguf",
           "--no-mmproj-offload", "--jinja", "--no-warmup", "--temp", "0", "--seed", "1",
           "-ngl", "0", "-t", threads, "-tb", threads,
           "-c", str(max(4096, args.max_tokens + 2048)), "-n", str(args.max_tokens),
           "--image", args.source, "-p", "SVG:"]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, check=True)
    match = re.search(r"<svg\b.*?</svg\s*>", result.stdout, re.DOTALL | re.IGNORECASE)
    if not match:
        sys.exit("Generation ended without a complete SVG. Try a larger token limit or a simpler crop.")
    svg = match.group(0)
    if ET.fromstring(svg).tag not in ("{http://www.w3.org/2000/svg}svg", "svg"):
        sys.exit("Generated XML has an unexpected root.")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=args.output.parent, delete=False) as f:
        f.write(svg + "\n")
    os.replace(f.name, args.output)


if __name__ == "__main__":
    main()
