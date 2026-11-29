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
