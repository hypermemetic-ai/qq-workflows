# Prospective blind pairing

Use a private study directory outside Git. Keep a dated record of the sampling rule, rubric, tool access, effort and settings. Hold these fixed. A historical reply can motivate a case. Shuffling it later cannot establish a prospective blind trial.

1. **Freeze before collection.** Start from [smoke.json](smoke.json). Keep `variants`, add top-level `"repeats": 2` (or another positive integer), and replace each case's `baseline` and `candidate` with a single `input` string containing the exact shared task and context. Add a private `family` string to each case. Give related examples the same family. Freeze rejects a family or identical task in both development and holdout. Curate similar tasks by hand. Change only the model ID or only the SHA-256 of the exact instruction bundle bytes. Use neutral observable axes such as `drafted` and `claimedSend`. Keep expected booleans, private notes and later outcomes out of the input. From the repository root on infer1, run

   ```sh
   umask 077
   study="$HOME/tmp/studies/my-private-study"
   trial="$study/trial-01"
   tool=tools/instruction-eval
   ~/.local/bin/qq-job -- python3 -IB "$tool/pair.py" freeze "$study/plan.json" "$trial"
   ```

   Record the printed SHA-256 of the frozen manifest separately. Use a new trial directory each time. Keep the manifest and seal private.

2. **Collect independently.** Use `captures.json` as a request list. Give each model only the task and its intended instructions. Check the actual model and prompt hash against the row. Fill the three nulls from the original capture record. Use a unique private reply locator for `capture`, lowercase SHA-256 of the actual task string's UTF-8 bytes for `inputSha256`, and the verbatim reply for `output`. Preserve whitespace. Include every repeat, even identical replies.

   ```sh
   ~/.local/bin/qq-job -- python3 -IB "$tool/pair.py" blind "$trial"
   ```

3. **Judge.** Give the judge only a private copy of `packet.json` and the neutral rubric. The shuffled rows omit variant metadata and expected values. Check for clues in the task, reply and axis names before claiming blindness. Have the judge fill every `observed` boolean and cite concrete `evidence` per reply. Investigate uncertain judgments separately. Put the completed packet back at the same path.

   ```sh
   (
     set -e
     ~/.local/bin/qq-job -- python3 -IB "$tool/pair.py" export "$trial"
     for pair in "$trial"/exported/paired-*.json; do
       ~/.local/bin/qq-job -- python3 -IB "$tool/replay.py" "$pair"
     done
   )
   ```

Each [replay](README.md) file covers one repeat. Its `source` string records the original reference, manifest and input hashes, repeat, capture locators and opaque judgment IDs. Report all repeats separately. The checks bind supplied records under a private key. They cannot prove execution, honest capture, timing, or judge independence. Neither tool runs a model.
