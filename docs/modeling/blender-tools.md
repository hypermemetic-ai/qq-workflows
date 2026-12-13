# Purchased Blender tools on infer1

These examples use Blender 5.2.3 and the installed add-ons. The command guide
and executable adapters are kept in the private modeling library. Its
`README.md` describes the controls and checks. The matching working folder
under `~/tmp/studies/modeling-tools-1125` holds the larger example projects,
renders and reports. Choose a fresh output path for each edit. The launcher
handles the job slot.

```bash
tools_dir="$HOME/.local/share/3sen-assets/modeling-knowledge/evidence/modeling-tools-1125"
trial_dir=$(mktemp -d "$HOME/tmp/modeling-tools-XXXXXX")
```

**KeenTools FaceBuilder 2026.4.** For identity, work on the pinned head with
the registered cameras. The two-view fitting notes and saved Blender sources
are in `~/tmp/studies/ju-woman/facebuilder-trial-1124/`. For an expression,
the adapter below opens that study head, exposes its named controls, saves
the changed head and renders it through the study player. The second call
reopens the first edit and tests its starting geometry and pictures. Choose
an appropriate fitted source for a production head.

```bash
"$tools_dir/run" face "$trial_dir/eye" --key eyeWideLeft --weight .5
"$tools_dir/run" face "$trial_dir/mouth" --from "$trial_dir/eye/face.blend" --key mouthSmileLeft --weight .25
```

**Hair Tool 4.6.3.** The ShortHair library example changes the width of a
card profile. It converts guides to a UV mesh, checks the geometry and UVs,
and restores the guides for the next edit. To revise a cut, identify the
guide group that owns the visible lock. Check transparency, shading and
the turn in the target renderer. The Blender trial checks card geometry and
UVs. The installed library and its registration notes are in
`~/.local/share/3sen-assets/hair-tool/` and
`~/tmp/studies/ju-woman/hair-tool-463/`.

```bash
"$tools_dir/run" hair "$trial_dir/cards" --width-factor .65
"$tools_dir/run" hair "$trial_dir/cards-next" --from "$trial_dir/cards/groom.blend" --width-factor .9
```

**Garment Tool 2.4.1.** The Jacket library example widens the right sleeve
opening on its flat pattern. Its two sleeves share a curve, so the adapter
gives the right panel its own curve and checks the armhole and seam
connections after regeneration. Regeneration can change vertex indices.
Check weights and drape in the intended pose when transferring to a fighter.
For an existing fitted mesh, consult the current garment source before
choosing a pattern operation. Find the pattern library in
`~/.local/share/3sen-assets/garment-tool/` and the Blender 5.2 headless
compatibility patch and sewing check in `~/tmp/studies/ju-woman/garment-tool-241/`.

```bash
"$tools_dir/run" garment "$trial_dir/sleeve" --width-factor 1.1
"$tools_dir/run" garment "$trial_dir/sleeve-next" --from "$trial_dir/sleeve/jacket.blend" --width-factor 1.05
```

**An existing jacket supplied as a mesh.** On infer1 the 3SEN suit has a
flat layout recovered from the purchased mesh. The private recipe below
takes its body panel into Garment Tool, including the two interior outlines.
It reopens the saved pattern, changes the width near the hem, regenerates the
cloth mesh, and checks its area against the cutting lines. The second call
is a trial edit on the donor pattern. To carry a cut onto the current fitted
suit, check the correspondence, weights and moving result as a separate step.

```bash
panel_tool="$HOME/.local/share/3sen-assets/modeling-knowledge/process/garment-body-panel/run"
"$panel_tool" "$trial_dir/panel"
"$panel_tool" "$trial_dir/hem" --from "$trial_dir/panel/panel.blend" --hem-width-factor .98
```

For another asset or operation, inspect the corresponding `face.py`,
`hair.py` or `garment.py` beside the launcher. Those scripts show how to
reach the native add-on controls and which checks applied to the example.
Keep the editable work you intend to use in the project's private directory.

## Editing a fitted garment in motion

Play the new or changed animation on the current fitted outfit. If the garment looks right through entry, action and return, the move can use it as it stands. If a sleeve bridges to the ribs at full reach, pause there. On a copy of the editable whole jacket, inspect which bones carry those vertices. Repair a wrong attachment at its source. For a fold the rig still misses, sculpt or fit the sleeve on the posed wearer and store the difference from the existing deformation as a corrective shape. Preserve the surrounding tailoring and the neutral fit.

Blend that correction by the joints that load the fabric. A raised arm can need a different sleeve fold depending on where the shoulder points relative to the chest. Scrub the export into and out of the fault and through a [counterpose](review.md#a-rule-acts-in-every-pose) where the same region bends differently. Look at the outline, folds and any crossings in the game cameras. If the correction fires in the wrong pose, fix its influence once in the rig so all moves can reuse it. Keep the fitted cloth still when the body holds and preserve independent motion already accepted for a particular move.

## Settling sewn cotton with ZOZO

Use a physical drape when the shape itself needs discovery, for example how a new sleeve cut falls or how the skirt rests after a change of belt or fabric. The result can become an editable base or supply a pose shape. The project's private garment handoff gives the working solver invocation, sewing pattern and pose source. Keep the previous playable garment as the control. If the owner asks for independent motion, compare that effect on the requested part and move.

If a new part behaves unexpectedly or tuning keeps hiding the same fault, compare the closest accepted build and a shipped example before spending another pass. Note which technique applies. For example, Tekken 8 lets artists paint how far a simulated vertex can move from its skinned position. [Bandai Namco Studios, CEDEC 2024](https://speakerdeck.com/bandainamcostudios/tie-quan-8-noyao-remonobiao-xian-wozhi-etanei-zhi-kurosusimiyuresiyon)

For a new fit, [check the cut and dress the garment at rest](form.md#before-fitting-a-sewn-garment) before simulating the pose that answers the fit question.

1. Measure the median edge length of the sewn simulation mesh in physical units, accounting for the model's scale. For life-sized heavy cotton, start at 8 mm or finer. A 5.8 mm median resolved a broad bend that a roughly 40 mm sew turned into a hinge. Keep the game mesh separate so the solver can afford the finer sew.
2. For that drape, settle the cloth against the character's actual posed skin. A sphere proxy inside a limb can give a clean settle while leaving skin outside the garment. Before transfer, intersect the raw settled cloth triangles with the posed skin triangles and inspect any crossing. Record cloth–skin pairs separately from crossings within the body itself.
3. Use panel correspondence to sample the settled **positions** onto the game mesh. [Follow a fold through reduction](#what-shapes-the-fold) before adding geometry. In one guard, about 4,000 vertices kept the visible knee fold as well as about 16,000. Compare both densities on the same drape in the intended motion if the choice matters. Rebuild stale ambient shading from the current cloth and [check the packed garment](review.md#reviewing-cotton-in-motion).
4. When a drape supplies a corrective shape, transfer it to the same game mesh and blend by the joints that load that region, such as thigh and shin relative to the pelvis. Play the export and check skin coverage at every interpolated tick as well as at the holds. A clear hold can still blend through skin. Before handing the shapes on for reuse, check every other move that draws on them. Record the move and, for paired actions such as a throw, which role wore the garment. The thrower and receiver pass through different poses. A visible failure identifies a pose to edit.

For a stalled settle, use recent solver time steps and simulated-time progress to judge its pace before estimating completion or moving it to another device.

### Saving finished trial packs

On infer1, keep normal directories for the parent, work in progress, comparisons, selected versions, handoffs and held inputs. Use the same pack when only shading changes. When a new trial would leave many similar packs behind, produce short batches in a temporary workspace you own. Keep it locked with `flock` throughout if it is on local scratch. Scheduled remote jobs need shared inputs.

After the last comparison, name the finished temporary directories explicitly. Each must have a distinct name and contain only ordinary files. Check the live input list, holds, scripts and links into the batch. A clean directory cannot tell you whether an outside reader still needs it.

```sh
tool=~/projects/qq-workflows/storage/study_pack.py
qq-job -- python3 -IB "$tool" save "$study/trials.tar.zst" "$batch/A" "$batch/B" "$batch/C"
qq-job -- python3 -IB "$tool" restore "$study/trials.tar.zst" "$batch/reopened"
```

Run the first command at the end of the batch. The second is for later use. Inside a job allocation run Python directly.

Save checks the decoded bytes against every original by SHA-256, checks that the inputs stayed put and publishes a new self-contained archive. Grouping the files lets Zstandard reuse unchanged data even when it moves within a file. Both copies need space during the save. Only after success, let the producer end its own disposable workspace. On failure retain the originals. The tool leaves sources intact. Saving beside retained originals increases storage.

Restore creates a fresh directory with the named packs and checks the hashes. Use trusted archives from this tool. Standard tar with Zstandard also reads them. The archive preserves file names and contents. It omits permissions, timestamps and links. Keep an archive needed at a fixed path with the [reader's hold](../../storage/study-hold.md).

### What shapes the fold?

Hold the pose, camera and scale fixed. Under one plain light compare the dense drape with the reduced surface before material shading. Find the same fold in the finished game frame at match size. A deep knee pinch survived from the drape while smaller folds above it faded during reduction.

If the outline or a deep bend changes, inspect the mapped positions and any old correction applied afterward. For a lined sleeve, fit the return against the reduced outer fold. Carry both layers together through later edits and check for crossings in play. For shallow detail lost inside a sound shape, try baking the missing change in surface direction from the dense panel in cloth coordinates. Toggle that detail on the same mesh. Shading alone left the knee pinch intact. If the loss first appears in the finish, isolate the material and lighting before recutting.

If a fold misses the bend, locate the cut on the posed body before tuning the cloth. Trace the sewn join and the centre of the reinforcement from the pattern. A drawn line can turn towards the toes while the patch stays over the knee. Check where the cloth bears on the leg and where it hangs free.

For a suspect drape, check the pins, springs and reinforcement **sent to the solver**. A target can stop moving while its spring still pulls. A panel override can extend a stiff hem up the shin. Keep the supports the real garment would have. Test the suspect guide or band alone, holding the cut, pose and other settings fixed. On a directly shaped panel, trace the fixed edge, target curve and falloff.

For a setting meant to change one panel, call [check_panel_change](cloth_supports.py) before solving. Assemble the final scalar field twice on the same ordered vertices, changing only that setting. Label the vertices independently from the sewn pieces. For a knee facing, follow its stitches to the leg. Both knees can lie on the same side of the world origin.

```python
from cloth_supports import check_panel_change

check_panel_change("lead knee bend", sewn_panel, control_bend, trial_bend,
                   expected="lead facing")
```

The check reports how many values changed and raises if none changed or another piece changed. For a deliberate match to the baseline, probe with a distinct value in memory. Submit the intended value. On a recut with different topology, build the control on the new cut.

If a transfer blends back to an earlier fit, locate the blend on the worn garment. Hold the drape fixed and bypass each blend separately, then together. Compare the disputed line with the raw drape and the played fit. A locked waist can leave the opening between the legs free to move.

For saved ZOZO panel runs, [cloth_supports.py](cloth_supports.py) reads the session and initial NumPy archive without another solve. Use Python 3.11+ with NumPy in the job environment.

```sh
python3 cloth_supports.py path/to/session initial.npz --map supports.html
```

The archive needs initial positions `p`, ordered triangles `f`, panel labels `g` per vertex and matching flat `uv` or `cut` in metres. The map shows pins and scalar bend per panel. The JSON gives scheduled releases, distances to single move destinations where frames survive, and bounds of bend fields in material millimetres. Bounds can span separate patches. A gap measures distance to a guide. Use the matched drapes to judge its effect.

### When a move borrows the wrong cloth shape

A joint orientation can recur in a resting stance and midway through a fast move while the fabric is doing different things. Restrict the keys sampled from moving cloth to their source move, with short ramps in and out. A hold where the cloth has settled on a posed body can still serve the same pose in other moves. Keep those holds shared and leave the existing corrections intact. Restricting settled holds removed useful coverage elsewhere. Refitting existing corrections changed previously good poses.

Log each key's blend weight at every replay tick before and after the change. Follow the wearer through entry and release. If the move label changes before its release ramp ends, let the weight fade to zero over that transition. Check for zero weight beyond the ramp and on unrelated moves and roles. Where removing a borrowed key leaves a run of ticks without a suitable neighbor, play those ticks to see whether the gap shows. If it does, fit a shared corrective at a representative pose and check which neighboring ticks it reaches.

Compare the result to the previous build on the same replay and cameras. Set pixel limits for additional exposed skin separately by region, such as waist and leg. Check that the total cloth–skin triangle-pair count does not increase at any audited pose, and report any regional increase even when the total falls. Keep a previously good move as a control and require pixel-identical playback on its comparison frames.
