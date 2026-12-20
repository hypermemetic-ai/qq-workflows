# Independent creative review

When an independent review is assigned, keep the first viewing blind to the diagnosis. Give one independent reviewer the candidate, intent, reference and owner's choices. Withhold the edit list and complaint.

> What, if anything, would you change? Show me where it matters in play.

See the whole first at playing size. For motion, check whether Video Understanding is available. Start with the film at 1×. Check brief events at full cadence if possible, then compare matched details. Name the viewing method. Frames alone leave real-time impact open. A tie or no change is fine.

Identify the version seen. Check disputed passages and later edits against it in the outgoing view. Distinguish a technical finding from an artistic choice. The owner has the final artistic call.

## A closer look

For a local clip on infer1, pick zero-based film frames. Each crop adds one row at native size (left, top, width, height in pixels). For example, follow the same region in both halves of an already aligned, vertically stacked comparison.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- ~/tmp/venv-cv/bin/python -I ~/projects/qq-workflows/tools/film_detail.py \
  pair.mp4 detail.png --frames 42 48 54 --crop 98 82 348 270 --crop 98 626 348 270
```

Omit both crops for whole pictures. The tool preserves the film’s alignment. It does no tracking or scoring.
