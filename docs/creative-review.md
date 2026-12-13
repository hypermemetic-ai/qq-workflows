# One fresh look

Give one independent reviewer the candidate, intent, reference and owner's choices. Withhold the diagnosis.

> What, if anything, would you change? Show me where it matters in play.

See the whole first at playing size. For motion check this session for Video Understanding. Start with the film at 1×. Check brief events at full cadence if possible, then details. Name the viewing method. For frames alone, leave real-time impact open. A tie or no change is fine.

Artists can experiment, self-check and show labelled previews. Leads verify open concerns and later edits in the outgoing view. Keep owner decisions. The owner has the final artistic call.

## A closer look

For a local clip on infer1, pick zero-based film frames. Each crop adds one row at native size (left, top, width, height in pixels). For example, follow the same region in both halves of an already aligned, vertically stacked comparison.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- ~/tmp/venv-cv/bin/python -I ~/projects/qq-workflows/tools/film_detail.py \
  pair.mp4 detail.png --frames 42 48 54 --crop 98 82 348 270 --crop 98 626 348 270
```

Omit both crops for whole pictures. The tool preserves the film’s alignment. It does no tracking or scoring.
