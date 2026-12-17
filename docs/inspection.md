# Inspecting evidence without filling the conversation

Before opening a large batch, ask one question that could change the design. Try a temporary inspection for bulk reading. Keep the decision, contrary evidence and source pointers in the conversation. Check the latest owner direction and reopen decisive details before relying on the result.

## The boundary

The architect still decides what to make, how to make it and whether it worked. Decide what the evidence would have to show first. For instance, a retreat followed by a jab can show how the feet reverse. To use it to time a reply to pursuit requires an incoming threat and an unbroken view through the reply.

Keep the originals where the work already lives. Pass ordered files to one temporary view of the saved conversation. Its short answer comes back as an ordinary tool result. Refer to the file, frame or row when using a finding. There is no separate report to maintain.

A missing observation is unknown. If a detail now matters, ask a narrower question of the originals. For instance, which part of the rear sole is visible during the reversal? Bring the exact image or passage into the main conversation when direct judgment requires it. Keep any useful sequence even when a cut invalidates a timing claim. A finding that changes the premise reopens the design. No inspection grants approval or lifts a hold.

## Codex pilot

Run inside the current Codex session. Use the same account, CLI and selected speed. On infer1, for example, in fast mode with a sequence of ordered image pairs:

```sh
~/.local/bin/qq-job -- python3 -IB ~/projects/qq-workflows/tools/inspect_context.py \
  --tier priority 'Top then bottom at 25 fps. What supports timing the reply to pursuit? Cite the image numbers.' \
  ./pairs/{01..22}.png
```

Omit the job wrapper off infer1 and use the checkout path. Omit `--tier priority` for normal speed. Use `--codex PATH` if the session package or CLI on PATH is unavailable. Choose ordinary direct reading for small inputs. Each inspection pays for another model call with the saved context and evidence. It cannot shrink history already in the conversation.

* Use trusted material only. Select 1–64 nonempty local files in reading order, up to 32 MiB combined. PNG, JPEG and WebP are images. Other files must be UTF-8, up to 128 KiB total. Provide the mapping to original frames or rows with the question if needed. Use stills only for claims stills can support.
* The helper reads the current `CODEX_THREAD_ID` in a separate stock app-server. It requests an ephemeral read-only fork, checks the model and provider, requests the saved effort, supplies captured bytes and accepts a completed final answer up to 4,096 characters. It starts no parent turn. It requests that extensions, hooks and action tools be disabled in that process, and refuses unexpected activity. This is not an isolation guarantee against hostile input, a custom configuration or managed hooks.
* Current support is paginated Codex histories with a visible user message and saved model and effort. Tested with Codex 0.177.1. A saved snapshot may lag live work or already be compacted. A change of visible user message or source during the check invalidates the answer. A queued correction may still be invisible. Always reconcile with the active conversation. On refusal, check the source and current brief, or inspect the smallest decisive extract directly.
* Temporary describes **later model input**. It promises neither deletion from storage nor identical attention. This is a separate inference with inherited context. Previous records, jobs and access rules stay in force. Do not put secrets in questions or inputs.

## Portability and verification

This command uses the [Codex app-server](https://learn.chatgpt.com/docs/app-server) directly. A future host needs a saved design context, an isolated inspection and a way to return a finding and reopen its evidence. Test the next actual model request, including after restart. A short visible transcript alone proves little.

```sh
python3 -IB tests/inspect-context-test.py
CODEX_TEST_BIN=/absolute/path/to/codex python3 -IB tests/inspect-context-test.py
```

Use the normal job wrapper on infer1. The second command adds a local scripted provider in a disposable home. It checks the helper on a real CLI, with no live model call. The conversation keeps the original hold and the returned finding. Only the fork request contains the extra question, text marker and image.

For Claude Code, test the [SDK’s session fork](https://code.claude.com/docs/en/agent-sdk/typescript#forksession) with the same controls before use. A copy can persist. Check its lifetime separately. Avoid rewinding a live conversation that can receive corrections. There is no Claude adapter or general change to project instructions in this pilot.
