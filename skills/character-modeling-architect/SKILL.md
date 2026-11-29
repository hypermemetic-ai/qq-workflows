---
name: character-modeling-architect
description: For the parent architect directing 3D character modeling. Select a reference and editable control, equip a modeler for a face, groom or garment revision, and judge the result in the target renderer.
---

# Direct a character modeling round

Start with the project's current-state note. For 3SEN, the entry on infer1 is
`~/.local/share/3sen-assets/modeling-knowledge/README.md`. It points to the
current handoff, reference, source and last owner verdict. At resumption,
check the handoff against any later decision. A liked feature or a preferred
member of a pair has exactly that scope.

**Choose the job from the whole character.** Look at the design and the kept
model from matched views, at playing size and through the relevant motion.
Ask what a person seeing the character cold would send back first. Pick a
visible problem that a modeler can recognize again after an edit. When two
looks would both satisfy the evidence and the choice matters, show the owner
the difference.

**Give the maker a working start.** Supply the original pictures, the
editable version, what should carry forward, a command that reproduces the
control and the view that exposes the problem. Have the maker read the
pictures before considering a proposed fix. Use the tool that owns the
feature on this asset. For purchased Blender tools, take the applicable
command and its limitations from the [tool guide](references/handbook/blender-tools.md).
Put those details directly in the assignment. For a blinded practice task,
stage the needed commands and inputs inside the worker's allowed folder.

**Ask for evidence of the edit.** Get back a source that can be reopened,
the command to reproduce the candidate, matched before/after images, and
the movement or angle where the candidate is weakest. For clothing, check
hidden depth on the original wearer and the revised drape on the moving
fighter. For a likeness that has stalled, swap corresponding regions
between aligned pictures both ways to find which feature carries the
difference, then judge a real 3D candidate from the other views.

**Decide which version advances.** Give an independent reviewer the target
and shuffled pictures at the same camera, light, pose and scale. Keep the
edit list and answer key with the architect. Ask which is closer, where it
shows and whether the difference survives at playing size. Allow a tie.
Read the finished answer before opening the key. Use a second order and
fresh eyes for a close call. A measurement can explain what moved. The
pictures decide whether it looks better. Record which source is kept,
why, and the owner's verdict when given.

**Choose the next job afresh.** A comparison of two cuffs can miss the
stiff hem they share. Periodically show the chosen whole fighter to a fresh
reviewer without the pair or the list of fixes. Keep the private handoff
current so another architect can resume with the same control.

For the actual 3SEN capture command, use the current character handoff.
The private notebook's `process/tools-mine/` holds the comparison builders.
For example, `mk_judge_game.sh` makes an anonymized game pair and keeps the
key outside the reviewer's folder. `mk_judge_whole.sh` prepares the whole
fighter beside stock. Inspect their required views and crops for the
assigned part. Judges receive the prepared pictures and their question.
The [modeling handbook](references/handbook/README.md) gives the detailed
face, form and review procedures.
