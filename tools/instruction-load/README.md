# Instruction inventory

Use one private JSON manifest per role, stage and task. Keep snapshots, real manifests and reports outside Git. Python 3, standard library only. From this directory run

```sh
python3 -I -B inventory.py example.json
python3 -I -B inventory.py /private/before.json /private/after.json
python3 -I -B test_inventory.py
```

Copy the synthetic example to start. Give each layer a stable name and a UTF-8 file relative to the manifest or an absolute path. Record the version and how you obtained each layer.

- `injected` belongs in this role's prompt at this stage. `advisory` informs it separately. `on-demand` is available if opened. Keep other roles in their own inventories.
- `source` measures the file, `rendered` the assembled text and `captured` an observed input. Only a capture establishes receipt. Use an empty rendered or captured file for a verified empty result. For missing evidence replace both `basis` and `file` with `missing` and a reason.
- In `decisions`, give each question one human assessment, `overlap` or `conflict`, with at least two distinct exact citations and the resolution or what remains open. Use `{}` for no assessments. The tool validates citations and rejects duplicate JSON keys. People judge meaning and precedence.

The report counts Unicode characters including line endings and whitespace-separated words, with SHA-256 over original bytes. Totals sum measured layers by delivery, without separators or deduplication. Exact repeated injected lines of eight words or more have one-based locations. Reflow and paraphrase escape this check.

Comparison reports both inventories and after minus before for matched layers only. Absent, unknown or reclassified layers are listed separately. Inspect these before claiming a reduction. Counts describe the supplied text and cannot establish total context, tokens or quality.
