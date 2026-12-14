#!/usr/bin/env python3
"""Compare input windows from impact and an optional common earlier cue."""

import argparse
import math


def window(clock):
    hz, impact, last = clock
    if hz <= 0:
        raise ValueError("clock rate must be positive")
    return (last - impact) * 1000 / hz


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for side in ("game", "reference"):
        parser.add_argument("--" + side, nargs=3, required=True, type=int,
                            metavar=("HZ", "IMPACT", "LAST_INPUT"))
    parser.add_argument("--early-ms", type=float, default=0,
                        help="also compare a cue this many ms before both impacts")
    parser.add_argument("--delay-ms", nargs=2, type=float, metavar=("GAME", "REFERENCE"),
                        help="model both button-to-picture delays in ms")
    args = parser.parse_args(argv)
    if any(not math.isfinite(t) or t < 0 for t in [args.early_ms, *(args.delay_ms or [])]):
        parser.error("cue lead and delays must be finite and nonnegative")
    try:
        game, ref = window(args.game), window(args.reference)
    except ValueError as exc:
        parser.error(str(exc))

    print("ms to last input | game | reference | reference minus game")
    for lead in [0, args.early_ms] if args.early_ms else [0]:
        cue = f"{lead:g} ms before impact" if lead else "impact"
        print(f"{cue}, gross | {game+lead:.2f} | {ref+lead:.2f} | {ref-game:.2f}")
        if args.delay_ms:
            g, r = args.delay_ms
            a, b = game + lead - g, ref + lead - r
            print(f"{cue}, modeled (-{g:g}, -{r:g}) | {a:.2f} | {b:.2f} | {b-a:.2f}")


if __name__ == "__main__":
    main()
