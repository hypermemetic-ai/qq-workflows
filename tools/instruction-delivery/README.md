# Assignment documents

Workflows owns the rules and method sources. The compiler turns a local manifest into the single version 1 file T3 reads at the start of a turn. Keep the real manifest, project IDs, thread overrides, private notes and output outside Git. Publishing makes the selected text available to the corresponding provider. Include only material appropriate for every recipient of a rule.

## Compile

Use Python 3.9 or newer. The command has two positional arguments and no dependencies.

```sh
python3 tools/instruction-delivery/compile.py MANIFEST OUTPUT
```

Try the [example](example.json) in a disposable directory first. On infer1 use the job guard from the repository root.

```sh
SLOT_LANE=light ~/.local/bin/qq-job --shell-command 'python3 -IB tools/instruction-delivery/compile.py tools/instruction-delivery/example.json "$QQ_JOB_TMP/instructions.json"'
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -IB -m unittest discover -s tools/instruction-delivery -v
```

For activation, use the approved private manifest for that machine and set OUTPUT to `<T3 home>/workflow-support/instructions.json`. Compile independently on each machine. Use an owner-only directory with an appropriate Windows ACL. On POSIX the compiler creates missing directories privately and writes a fresh 0600 file. It validates and reads all sources before replacing the output atomically in the same directory. A failure leaves the previous version in place. To roll back, compile the previous private manifest with its original sources. To unenroll a project remove its ID from the projects object and recompile. Check remaining legacy consumers before changing their registrations.

## Maintain the mapping

The [example](example.json) is the reusable mapping with synthetic IDs. Copy its rules into the private manifest, replacing the sample IDs in both projects and rules. Rebase relative source paths to the private manifest directory. Absolute paths also work. Replace or extend domain notes and effects guidance with authoritative project decisions and procedures. The shared animation and modeling methods come directly from their existing Markdown files. Keep the approved plan and live assignment in T3.

- `version` is the integer 1. A project is enabled by an entry in `projects`, including an empty object. Each project can set a default `domain` and a `threads` object mapping thread IDs to domain strings.
- Each `documents` entry maps its ID to an ordered, nonempty list of UTF-8 file paths. The compiler removes a leading BOM, normalizes line endings, trims outer whitespace and joins the files with a blank line. The published value is a single string. File paths are never appended to the body. Sources can themselves contain paths, links or private text.
- Each rule lists document IDs in order. Optional `project` (project ID), `domain`, `phase`, `role` and `workType` must all match exactly. Omission matches any value. First occurrence of each document ID wins across matching rules. Keep broad rules narrow in content. An omitted work type only matches rules without a work type.
- Workflows uses the bound domain and phase. Native threads use a thread override, then the project default, then `General`. A native delegate checks its own override first, then its parent's. Native plan mode selects `planning` for a lead. Native workers use `delivery`. The host advertises available work types through `orchestrator_capabilities`. Use the exact value with `delegate_task`. A method needs a matching rule for that role.
- Roles are `architect`, `implementation`, `research`, `design`, `test`, `review` and `general`. Native T3 defaults an untyped delegation to `general`. [Pi execution](../pi/EXECUTION.md#dispatch-and-delivery) derives defaults from the signed operation. Keep architect and specialist documents separate.

### 3SEN Models

Map `model` to the [character brief](../../docs/modeling/README.md) alone. Share that ID across both architect phases and the two delivery roles below. Keep `models` for the architect’s direction and `model-review` for the reviewer’s first viewing. When updating an existing mapping, replace the old source list and update both the architect and review rules. Leave older lessons and technical references available on demand. Keep character handoffs and evidence out of the bundle.

Before switching, compare the brief and its Humanoit links with the final 3SEN modeling guide and its pinned revision. Coordinate the switch between assignments and retain the previous sources for rollback.

## Check a rollout

Use synthetic markers before private input. Verify the actual developer instructions on a fresh request, after compaction, on resume and after changing provider or revising the plan. Verify each body occurs once, the old selection disappears, and the approved assignment remains intact. A compiled file alone proves only the input to the host.

| Example 3SEN context | Expected document IDs |
| --- | --- |
| Visuals architect, planning or delivery | visuals |
| Visuals implementation, animation | implement, animation |
| Visuals implementation, effects | implement, effects |
| Visuals review, animation | review, fresh, motion-review |
| Visuals review, effects | review, fresh, effects-review |
| Models architect, planning or delivery | models, model |
| Models implementation, model | implement, model |
| Models review, model | review, fresh, model, model-review |
| Disabled project | none |

The selection checks read compiled output and verify the full animation guides, one character brief and the boundaries between assignments. [Pi tests and constraints](../pi/RUNTIME.md#assignment-documents) cover the named local provider. T3 owns the other providers and Workflows phase and binding checks.
