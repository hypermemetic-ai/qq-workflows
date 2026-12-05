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

## Settling sewn cotton with ZOZO

Start from the project's private garment handoff for the working ZOZO invocation, sewing pattern and pose source. Keep the previous playable garment as the control.

For fitted fighting-game clothing, use the solver to make held shapes. Drive the garment from the body pose so the folds change as a joint bends and stay still when the pose holds. For intentional follow-through, such as a loose panel swinging after a turn, try that part on one move and compare the same replay with the effect on and off. Preserve secondary motion already accepted for a specific move.

If a new part behaves unexpectedly or tuning keeps hiding the same fault, compare the closest accepted build and a shipped example before spending another pass. Note which technique applies. For example, Tekken 8 lets artists paint how far a simulated vertex can move from its skinned position. [Bandai Namco Studios, CEDEC 2024](https://speakerdeck.com/bandainamcostudios/tie-quan-8-noyao-remonobiao-xian-wozhi-etanei-zhi-kurosusimiyuresiyon)

For a new fit, [check the cut and dress the garment at rest](form.md#before-fitting-a-sewn-garment) before settling the moving poses below.

1. Measure the median edge length of the sewn simulation mesh in physical units, accounting for the model's scale. For life-sized heavy cotton, start at 8 mm or finer. A 5.8 mm median resolved a broad bend that a roughly 40 mm sew turned into a hinge. Keep the game mesh separate so the solver can afford the finer sew.
2. At each held pose, settle the cloth against the character's actual posed skin. A sphere proxy inside a limb can give a clean settle while leaving skin outside the garment. Before transfer, intersect the raw settled cloth triangles with the posed skin triangles and inspect any crossing. Record cloth–skin pairs separately from crossings within the body itself.
3. Use the panel correspondence to sample the settled **positions** onto the existing game mesh. Compare the outline the game actually draws with the fine drape in the same pose and camera at native size. An old corrective applied during transfer can put a step back into a smooth silhouette. Transferring only shading normals left a pinched knee in place. Before adopting subdivision, compare the existing and denser game meshes with the same drape at native playing size. In one guard comparison, about 4,000 vertices kept the visible fold at the knee as well as about 16,000. Repeat the comparison for the garment and motion being delivered. If the game mesh carries per-vertex ambient shading baked from an earlier drape, rebuild that field from the current released cloth and [check it in the packed garment](review.md#reviewing-cotton-in-motion).
4. For a moving garment, choose holds where support or compression changes, including the return. Settle each on the posed character, transfer each shape, then blend them by the relevant joint orientations relative to the body (for example, the thigh and shin relative to the pelvis). Play the export and check skin coverage at every interpolated tick as well as at the holds. A clear hold can still blend through skin. Before handing the shapes on for reuse, check every other move that draws on them. Record the move and, for paired actions such as a throw, which role wore the garment. The thrower and receiver pass through different poses. An uncovered pose is evidence for where to try another hold.

For a stalled settle, use recent solver time steps and simulated-time progress to judge its pace before estimating completion or moving it to another device.

### When a move borrows the wrong cloth shape

A joint orientation can recur in a resting stance and midway through a fast move while the fabric is doing different things. Restrict the keys sampled from moving cloth to their source move, with short ramps in and out. A hold where the cloth has settled on a posed body can still serve the same pose in other moves. Keep those holds shared and leave the existing corrections intact. Restricting settled holds removed useful coverage elsewhere. Refitting existing corrections changed previously good poses.

Log each key's blend weight at every replay tick before and after the change. Follow the wearer through entry and release. If the move label changes before its release ramp ends, let the weight fade to zero over that transition. Check for zero weight beyond the ramp and on unrelated moves and roles. Where removing a borrowed key leaves a run of ticks without a suitable neighbor, simulate a new settled hold at a representative pose and check which ticks it reaches.

Compare the result to the previous build on the same replay and cameras. Set pixel limits for additional exposed skin separately by region, such as waist and leg. Check that the total cloth–skin triangle-pair count does not increase at any audited pose, and report any regional increase even when the total falls. Keep a previously good move as a control and require pixel-identical playback on its comparison frames.
