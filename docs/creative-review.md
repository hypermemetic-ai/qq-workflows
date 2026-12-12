# One fresh look

Give one independent reviewer the intended result, the reference, the candidate and the owner’s settled departures. Keep the maker’s diagnosis out of the first look.

> What, if anything, would you change? Show me where it matters in play.

See the whole at playing size first. For motion, start with the game-speed film in Video Understanding. Cover brief events at full cadence where available. Then use matched details where helpful. If you have only ordered frames, say what they show and leave what registers at speed open. A tie or leaving it alone is fine.

If the version changes after review, the lead checks the affected judgment in the outgoing view.

The artist can experiment, inspect their own work and show labelled progress directly. The lead checks the owner’s open concerns against the result and keeps the owner’s decisions. The owner has the final artistic call.

## A closer look

For a local clip on infer1, pick zero-based film frames. Each crop adds one row at native size (left, top, width, height in pixels). For example, follow the same region in both halves of an already aligned, vertically stacked comparison.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- ~/tmp/venv-cv/bin/python -I ~/projects/qq-workflows/tools/film_detail.py \
  pair.mp4 detail.png --frames 42 48 54 --crop 98 82 348 270 --crop 98 626 348 270
```

Omit both crops for whole pictures. The tool preserves the film’s alignment. It does no tracking or scoring.
