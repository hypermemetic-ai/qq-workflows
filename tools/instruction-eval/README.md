# Paired reply replay

Use [blind pairing](pairing.md) for new trials. From the repository root on infer1, use the installed Promptfoo 0.127.0 and Linux user/network namespaces. Elsewhere on Linux set `PROMPTFOO_BIN` to the absolute path of the same CLI and run the Python commands in a private working directory with a writable temporary directory in `QQ_JOB_TMP`.

```sh
~/.local/bin/qq-job -- python3 -IB tools/instruction-eval/replay.py tools/instruction-eval/smoke.json
~/.local/bin/qq-job -- python3 -IB -m unittest discover -s tools/instruction-eval -v
```

Replace the last argument of the first command with a private JSON file. Keep real inputs, capture records, judgments and reports outside Git. Use opaque IDs and safe group names. The report includes these, model names, prompt hashes and the input file digest. It omits sources, replies and evidence. If saving it, use a private directory and `umask 077`.

## Prepare each pair

- Follow [smoke.json](smoke.json). Its replies and hashes are synthetic placeholders. Keep synthetic controls and actual trials in separate files. For a model port hold the prompt fixed. For an instruction test hold the model fixed. Use the exact model identifiers and lowercase SHA-256 of each instruction bundle's exact bytes. Record settings and source provenance privately.
- Freeze unique case IDs, job, role, split (`dev` or `holdout`) and nonempty boolean expectations before examining outputs. Name each axis for an observable behavior. For restraint, set that behavior to `false`. Keep holdouts out of tuning.
- Capture the same underlying task and context on both sides without labels, judgments or answer keys. Use `source` for a private reference to the paired record. Save one verbatim nonblank output per side. Preselect the sampling rule. Put each repeat in its own paired file and report them all.
- Judge each reply against the same rubric, blind to variant where possible. Record every axis in `observed` as a boolean and give concrete support in `evidence`. A missing reply or uncertain label needs investigation before replay. Identical text in different cells is legitimate.

## Read the result

Promptfoo echoes each numbered, base64-encoded reply and compares supplied observations with expectations in separate assertions. Labels stay in test metadata. The runner verifies the exact echo, unique cell coverage and individual assertion results. It runs in a fresh private directory under `unshare -Urn` with a clean environment, telemetry, updates, cache, sharing and history disabled. It fails closed if isolation or verification fails.

No inference or automated judgment occurs. The runner cannot establish capture provenance, label quality or instruction causality. A zero exit means the replay verified, even with regressions. Read the match counts and paired IDs separately by job, role, split, axis and expected value. The smoke run should show `draft-only` improving on restraint and regressing on drafting, with `no-action` matched on both sides in holdout.
