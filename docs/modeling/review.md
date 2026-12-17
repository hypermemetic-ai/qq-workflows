# Review in the game

## The first fitting

Start with the character, chosen parts and pose that tests the design. [Draft for the wearer](form.md#before-fitting-a-sewn-garment) and [tailor](form.md#fitting-at-the-baste). Match cut, [raw drape](blender-tools.md#what-shapes-the-fold) and worn pose. Trace edits, folds, [both edges](#judging-the-assembled-outfit), [chosen parts, belt and seams](#chosen-parts-belt-and-seams). Check limbs in cuffs. Fix the first loss. Check whether to change the pose, refit or reattach.

## Testing in play

[Pin fit and motion](#the-inexpensive-handoff). Match player and flags. Scan both bodies. Tag inner cloth. [Trace skin by bone and motion](#visible-skin-in-motion). [Track cloth and skin through return](#does-the-garment-change-size). [Compare poses](#comparing-a-fitting) to the last shown and reviewed. Stiff? Check breath and return.

## Showing a choice

Reuse packs. Verify shaders. [Batch finished trials](blender-tools.md#saving-finished-trial-packs). Show [layers](#flat-cloth) close and as sent, losses, limits, [time and pixels](#checking-a-rendering-change).

For a fighter choice [run `fit_check.py game`](#checking-a-fighter-before-a-choice). Test T480 at 60 fps for a full match. Check stage and fit on screen.

## The finished figure

Give the dressed figure [one fresh look](../creative-review.md) at play size before looking closely. Compare the exact version to the intended character, chosen parts and reference. Does it keep its proportions, weight and freedom to move from both seats? Point to what, if anything, merits changing. Name the view and how you watched. The lead [checks disputed details and later edits](#running-an-independent-review).

## Seeing the delivered character

Use the intended renderer, camera and size. Compare the whole character to the design and the chosen version. A turn can reveal depth, a light sweep a painted highlight. Magnify the feature in question when it helps explain what you saw.

### Checking a fighter before a choice

When putting a fighter forward for a choice, check the exact pack in the installed game. On infer1 use a known working raw game replay. Keep the private player's own replay for the motion comparison.

```sh
SLOT_LANE=light ~/.local/bin/qq-job -- python3 -IB ~/projects/qq-workflows/docs/modeling/fit_check.py game "$pack" "$input"
```

Keep the output with the shot. Reuse it while the installed build, mesh, fold maps and input match. Exit 0 means the mesh loaded, the replay agreed and the count met that build’s rule. Exit 3 reports a conflict. Exit 2 means incomplete evidence. A rejected format can still yield a usable count. The game counts the body and all six standard hand shapes separately from the extra shapes between poses.

Include the last line with the draft and name any gap beside the preview. Say where the fighter works today. Include missing motion, shader or move support even when the mesh loads. Make clear what a yes would select and what still needs work. A rough study can go out as such. Keep the chosen look as the control. Measure frame time separately before proposing a visual compromise.

### Checking a rendering change

Verify the stage and fighter in each run against the approved view. Trace the loaded assets or baked inputs to the build, including terrain, shaders, mesh and pose overrides. A stage name can survive a rebuild. A file in the kit can go unused. Check landmarks and stance in a saved frame. Label each comparison row with the stage version and fighter, including stock controls. If a row used the wrong inputs, set its timings aside and correct any totals that included it.

Before recommending a stage or fighter for play, check the proposed look on the weakest target. For 3SEN the T480 needs a steady 60 fps. Use short exchanges to diagnose problems. For a sustained frame rate, replay a full match in each affected lighting condition. Verify the recording includes varied moves, hit effects, knockouts and round transitions. Record the GPU, build, replay, fit, scene and output resolutions, settings and target rate. Reuse a matching run. Recheck changes before landing. If the target is untested or misses budget, keep that gap open with the performance owner.

Report how much play the recording covers and how long the run actually took. For each run, give the late count and total, the worst margin against the frame budget and the longest late streak. Match the slowest stretches to the pictures on screen. Distinguish when a slowdown occurs from what caused it. A headless run can expose a miss. Confirm sustained pacing on the display before calling it steady. Keep any cheaper version beside the approved look for a decision.

Time the proposed fallback itself alongside the approved look and the current game. Name what changed. A flat shader can change the pipeline too. Keep that diagnostic separate from the candidate and from any claim about geometry cost.

Before attributing a cost, check which draws ran and which edits reached each shader. Save the substitution file with the run. For single-use edits, give the exact player-side path and the intended shader labels in file order. For example, to replace one fighter fragment and one stage fragment, run

```sh
python3 -IB docs/modeling/fit_check.py substitutions run.log "$shader_file" scene stage
```

Exit 2 means the log failed to confirm the plan. Check for skipped fragments, including stage code appended after substitution. For deliberate multiple matches, check each index, label and count against the plan directly. A match confirms a source edit. Verify that the pass drew in the measured scene.

Use the project's performance record. Time release builds in both orders with the same startup, moves and view. On infer1 use `scripts/three-sen-cost` for GPU time. Check intervals separately with `THREE_SEN_FRAME_LOG` and GPU timing off. Keep startup, long intervals, competing work and repeats visible. Headless spacing measures the game loop.

For a claim of unchanged pictures, compare every raw frame of the same replay. For regular v13 builds on infer1, run from the workflow checkout with a fresh output directory. Set `frames` to the length under review.

```sh
SLOT_GPU=share slot python3 -IB docs/modeling/fit_check.py pixels \
  "$before" "$after" "$pack" "$replay" "$out" --stage starry-pass --frames "$frames"
```

This compares two distinct players at 1920×1080 and 120 Hz without shader substitutions. It saves input digests, logs and a hash per picture before encoding. Use `--dev DIR` for the same external motion assets on both builds. Otherwise each player uses its built-in moves. Repeat on the relevant lights, cameras, hands and actions, including overlap in motion. Keep the builds and controls fixed.

Exit 0 means identical bytes on that run. Exit 3 locates the first difference, counting from one. Inspect the difference in play and take a proposed visual trade-off to the owner. Exit 2 means incomplete evidence. Report what matched and on which device. Matching images can preserve an existing fit problem. Take timings without the picture comparison running.

## Running an independent review

Finish planned repairs and check the assembly in play before asking for [one fresh look](../creative-review.md). Ask how the figure stands and reads beside the design. Then bring back a stronger earlier example or a rejected version. What survived? What still misses?

Start with the last brief and amend it with the owner's new comments. Keep a disputed feature beside the version and view that exposed it until the comparison is answered or the request changes. A favorable comment on the chest covers the chest. Unchanged arm joints establish that the fit preserved a pose. To answer a concern about reach, compare the hands and elbows against the chest in the design and in play.

Keep the framing and light fixed. If the pose changes, compare the underlying figure from the design’s angle before fitting it. Use visible landmarks where clothing hides the body. Check the dressed result from both seats.

Carry a known miss into the final comparison with the strongest earlier version and the design. After a knee repair, follow both edges of each leg from hip to hem and the opening between them in the requested lights. Where does the cloth still bow out? If a disputed feature still fails, keep working even when another fold improved. Use measurements to locate the difference and judge it on the dressed figure.

The review covers the version seen. The lead compares later changes against it. If a change could alter the verdict on a concern or a strength, group the repairs into one focused independent recheck before recommending the replacement. Open a fresh task with the earlier finding, the design and the two versions. Start with the outgoing whole at match size, then the affected detail. After a sleeve recut, can you still read the hand from the far side? Record which build the reader saw. Keep that question open if the look changes again.

Technical changes that preserve the look stay with the lead. A labelled preview can go straight to the owner. In the completion consultation say what held up against earlier work and what still falls short. Continue on a visible miss within the brief.

## Chosen parts, belt and seams

When the owner chooses a piece, carry the source and the scope of that choice into the fit. A question about how a knot is tied calls for a look at the crossing. Keep the chosen knot when fitting, tightening or adding wear. Raise a proposed replacement with the owner before building it.

Check the outgoing piece against its source. The same texture can cover a new knot. Trace the turns and ends through the exported mesh. If reduction changes the topology, follow the source mapping. Compare the worn shape as well. The original knot can still hang loose.

Follow both belt edges around the figure. Check space under the wrap at several heights on the back, sides and turns. Look for where the cloth draws in and releases at each edge. A smooth curve can float above the jacket. Inspect the knot separately from above and from the side.

For an apparent slit, trace the mesh boundary at that spot and compare with stitch shading off. This tells you where to work. Judge whether the line is gone in the owner's view.

Follow each disputed seam from the flat pattern onto the worn panel. Where a straight run kinks, compare the stitching, the underlying surface and the same view without stitch shading. Check for a misplaced stitch, a pucker in the cloth or a turn around the body. Recheck the whole at game size.

## Flat cloth

Pick a feature you expect to read in play, like a broken highlight across the chest. Save a lossless match frame with just that layer switched on and off. Keep build, pose, light and camera fixed. Give the reader both versions alongside the last shown fit and real cloth worn at a similar scale.

Compare the whole pictures through the intended delivery path before naming the treatments. Which, if either, looks more like the intended fabric? Check that impression in matching native crops from those frames. A closer camera can change the filtering. If stronger weave adds a grid, does it disappear with the layer off? Does real cloth show it at that scale? Resolve a distracting pattern before recommending the treatment, even when it makes the weave easier to see.

If the pair already looks alike at native size, check that the material is active, how the weave maps to the worn surface and where filtering fades it. If the difference disappears on delivery, isolate resizing from encoding. Judge what should survive against similar cloth at that scale. Where the fold itself is missing, compare dense and reduced shapes under the same plain light.

When a limit changes the look, show what it costs against the better version. Cite the decision or test, count the same parts it counts and distinguish a format limit from an art budget. Report speed only from comparable timings. Leave an unmeasured cost open. Bring a proposed change to an agreed limit to the owner.

## Comparing a fitting

For stiffness in a film, [check the idle and return](#stiffness-and-stance-changes) before changing the pose. For a fitting change, hold the pose fixed and trace any drift.

For a note about a particular picture, start with the owner's words and the exact view they saw. Keep your interpretation separate. Before editing, locate each plausible feature on the whole frame. A long line down the inner leg can run beside a bend at the knee. Follow each to its endpoints. If the evidence still leaves a consequential choice, show the two locations together and ask which one. Continue independent work.

Give the maker and reader that source. Check the same feature on the outgoing fit. If the caption says a possible target was preserved, resolve that conflict before calling it repaired. Check what the change cost nearby. A hem can touch the thigh and still bunch up.

A sleeve can hang better because the hand moved away from the chest. Keep the last version shown to the owner, even if rejected, and the one the reader saw. Compare each with the actual outgoing build. Lead with the owner's open concerns beside the design. Bring back stronger earlier details that both recent versions might have lost.

For a held pose, [fit_check.py](fit_check.py) uses Python 3.11+ to read a v2 pose and a 120 Hz game export with camera and joint positions. Record each version once using its own files. Save matching frames from both seats. Keep the snapshots with the sheet.

```sh
python3 -I fit_check.py record outgoing --pose guard.json --rows rows.json --tick 430 \
  --fixed player ./player --fixed replay round.bin --asset mesh fighter.mesh \
  --view front front.png --view back back.png
python3 -I fit_check.py compare outgoing --seen shown --reviewed read \
  --design drawing.png --sheet comparison --concern 'Fold on the side' back@540,320,220,380 \
  --strength 'Knot and belt line' belt.png front@386,485,328,201
```

Use whichever baselines exist. Supply `--reviewed` only for the version actually read. Add fixed inputs for lighting or other controls. Check that the captures actually use those files.

Take `@x,y,width,height` in pixels from the cited PNG. With `--seen`, each cropped `--concern` outlines its location on the last shown frame and pairs the two crops. Repeat the option for competing readings. Check side, camera, light and landmarks before trusting the match. Use the whole view if the framing differs. For a first look before editing, use the shown snapshot in both positions.

Open `comparison/index.html` locally. For each view that changed since review, the sheet pairs the two versions at full frame and repeats any requested detail crops. A changed file tells you where to look. Each detail links to the full picture.

Exit 2 means the comparison could not be made. Exit 3 lists differences in authored channels, played positions or file hashes. Account for changed joints in the handoff, keeping deliberate changes with their reason and repairing unintended ones. Exit 0 means the recorded inputs match. Both versions can still miss the drawing.

### Stiffness and stance changes

Start with the reported clip. Compare its opening with an uninterrupted wait covering a full breath for each fighter. Measure the head, pelvis and hands. A quiet half second can hide a longer movement. Judge the held silhouette separately. Models owns posture. Visuals owns idle motion and the paths into and out of guard.

For a new stance, replay the same action on both guards in each seat. Check each fighter at their own return. The defender may settle first. A joint can follow the old path until guard starts, then move to the new target in a few ticks. A standing preview can show the choice. Before adopting it in motion, have Visuals [check both transitions and retarget affected paths](../animation/reference-review.md#changing-model-or-stance) with the paired takes.

For the v13 player, use short 120 Hz `JU_FIT_TRACE` recordings with matching `THREE_SEN_CAM_LOG` files beside them as `.cam`. Verify the loaded mesh and keep the player, inputs, view and all overrides except the pose fixed. Supply the longer breath period in seconds from the active settings, including the second fighter’s pace.

```sh
python3 -I fit_check.py stance idle.fit --mesh fighter.mesh --breath "$seconds"
python3 -I fit_check.py stance trial.fit --mesh fighter.mesh --before original.fit
```

Idle spans are the greatest separation between two samples in the first 60 ticks and in the recording, excluding the initial state. Map the actual cut separately. The paired check compares world positions at the final return to Stand. Exit 3 marks joints that match to a tenth of a millimetre for three ticks before entry and diverge in the first six ticks back. Inspect those frames. Exit 2 means incomplete or mismatched evidence. Exit 0 cannot rule out an earlier drift, a later adjustment or a stiff impression.

<a id="assemble-parallel-garment-changes"></a>

### Assemble the rough character

The lead owns the whole comparison as the work develops. Give makers the same editable base. Bring their changes into one working copy as they arrive. If a hand was shaped on the old arm, try it on the new arm while both are still easy to change. Keep useful experiments separate when the combined result loses something important.

Keep one outfit record and one integrator. Distinguish a selected part, a built assembly and the version verified in play. Check what the renderer loaded for each pose. A cached file can silently bring back an older belt.

<a id="an-estimate-names-its-scope"></a>

Estimate time to a picture for the part or outfit requested. Include any accepted work the player still lacks. A part trial can go straight to the owner with the change and any older pieces identified.

<a id="before-showing-a-worn-outfit"></a>

### Judging the assembled outfit

Show the current outfit standing and in guard at game size. Compare the chosen body and pose from the game cameras with the reference. A sleeve fix can leave the belt as the most obvious problem. Revisit the owner’s concerns in the views that reveal them. A centred knot core can still look off-centre once the tail exits are visible.

For trousers or sleeves, follow both edges of each limb all the way to the opening from front and reverse. In matched views, record the two edge positions down the length. Mark dents, the narrowest point around the bend and how far the outline widens again. Widths of 125, 101 and 115 pixels can look like a simple taper if you keep only the ends. Compare those places on the raw drape, played fit and stronger earlier cut. Show where the change looks worst. One view can improve as the reverse gets worse. A hollow already in the drape calls for checking the cut, supports and pose. Revisit the same fold in each light even if its shadow fades.

Check where the wrist or ankle sits inside the actual cuff. Fit a plane to the opening, intersect the worn limb with it and compare both centres and the space on each side in that plane. Check the same limb and pose on the previous fit. A clean contact test can hide a cuff hanging far to one side. Use these measurements to find what to judge against the design. A turn or intentional flare can put the limb off centre.

### Reviewing cotton in motion

Play through the relevant transition. If a fold flashes or a hem catches, inspect nearby frames beside the control. Check the effect back in motion.

<a id="a-rule-acts-in-every-pose"></a>

For a shared driver, compare the intended improvement and a counterpose where the fabric loads the other way. A raised thigh can look right while a backward step pulls the same panel through the belt. Check both players’ guards when they differ. Use contact tests to locate problems in the exported mesh, including between good poses.

For a suspicious dark mark, hold geometry, view and lighting fixed while isolating the shading inputs. A dark band behind a knee survived switching off the fold map. Rebuilding the packed ambient shading from the current drape cleared it.

## The inexpensive handoff

Keep the editable source, working render command and one revealing comparison with the decision it supports. A request for an existing picture can use the saved artifact directly.

When the comparison settles a repair within the brief, use the better fit for the next pass. Ask the owner only about a real choice, such as losing a silhouette they chose. Keep unresolved faults open even if the owner likes the improvement.

Send active users a frozen preview as soon as it serves their purpose. If their current motion correction is missing, name the gap and test the combined version with them now. Keep the working pair available until the replacement is usable. Mark trials and motion limits. Publish each accepted fit promptly for its agreed use. Keep one current pointer and leave earlier versions reproducible.

Give active users the exact mesh, guard, lighting and movement overrides, the compatible player and one working replay. Say which actions you tested, where clipping remains and what is untested. If a sleeve fix changes only an override, identify what it replaces and which checks you repeated. Confirm receipt separately from use in a capture.

Run the recipient's command from their usual starting point. Check the loaded mesh and overrides in the player log against the frozen files. A launcher that requests a GPU slot can restart with a different outfit or substitution.

For a v13 motion comparison, repeat the chosen take on both sides through the recipient’s launcher. Match the player and reaction switches against the action’s approved recording with [preview_source.py --clip and --match](../animation/reference-review.md#changing-model-or-stance). Check the actual contact and return. If an older control is intentional, name the visible difference in the outgoing note. Keep any unmatched action open with its maker.

### Does the garment change size?

For a new fit in motion or a change to how it moves, follow both figures from guard through the action, hold and return. Start with the whole outgoing movie at game speed. Check adjacent pictures at native detail, especially over transitions. A sleeve can widen and stay wide until it shrinks back to an identical guard. Watch the whole sleeve beyond the repaired shoulder. Check other affected panels in the same pass. Report any limitation to frame-based review.

To locate a suspected change, follow the same material on the played surface. Prefer positions after all movement corrections. Label estimates from a matching CPU model. Hold the cut, pose trace, inputs and view fixed while isolating a correction. Repeat on both sides. Compare each limb with its own guard and check for exposed skin separately.

Before tightening cloth, measure the body underneath in the same frame and direction. A straightening arm can project farther even at constant sleeve width. Check the cloth and skin at the elbow alongside a fixed section of the upper sleeve. Forcing the extended elbow into its guard outline can expose skin.

For a closed section such as a sleeve or trouser leg, [cloth_section.py](../../tools/cloth_section.py) uses NumPy and SciPy. On one layer, select edges on the intended limb at several stations. Cut once in guard. Keep vertex order and topology fixed, even when a different fold crosses the plane. If the limb doubles back, use the optional `keep(points)` predicate at binding to select only the desired loop.

```python
from tools.cloth_section import Section, compare

ring = Section.bind(guard_vertices, edges, station, limb_axis)
guard_sample = ring.measure(guard_vertices, station, limb_axis, max_gap=gap_limit)
trace = [ring.measure(v, origin, axis, max_gap=gap_limit)
         for v, origin, axis in posed_samples]
events = compare([sample.width for sample in trace], guard=before,
                 engaged=hold, returned=after, pictures=source_rows)
```

Use the local limb centre and axis at each tick. The widest unsampled arc in degrees measures coverage. Choose the limit from a well-sampled section. Reject sparse arcs and check that the selection follows one surface. For open panels follow named edges and landmarks instead. Width is the average projected breadth around the axis in the input units. It cannot measure fabric stretch, circumference or volume.

Pass separate half-open row ranges for the starting guard, active interval and settled guard. Map each picture of one continuous shot to its actual source row, including any repeated frames. A pose log can start one row before the video. Check the largest growth and shrink on both clocks and compare the held median with guard. Inspect those moments in context. Preserve intentional folds and movement. No universal width limit decides the look.

### Visible skin in motion

Standing approval covers the standing view. While motion checks run, label the handoff provisional for movement. Before clearing an action, check both complete figures on the outgoing build, from entry through return. Use full skin, both seats and the actual camera. A sleeve repair once passed while a knee opened below both the material mask and the picture crop. Keep the failure as a control.

For v13, use [fit_check.py](fit_check.py) to make a separate diagnostic from the exact movement substitution. Run the same replay with that file as `THREE_SEN_PERF_SUB`. Keep the player log and ordinary movie. Match inputs, pose traces and camera. Repeat for each replay in the handoff. Use fresh paths and keep the files unchanged. The player log identifies paths but cannot detect later edits.

```sh
tool="$HOME/projects/qq-workflows/docs/modeling/fit_check.py"
python3 -I "$tool" skin-tag day.sub tagged.sub
# Record tagged.mp4 with tagged.sub and save player output in tagged.log.
qq-job -- "$HOME/tmp/venv-cv/bin/python" -I "$tool" skin-scan tagged.mp4 \
  --source day.sub --tag tagged.sub --frames 266 > spots.jsonl
```

Use the expected recording length. The scan needs OpenCV with FFmpeg. On the failing control add `--witness 98 1426 798` using a known exposed pixel from that recording. Pictures start at one, coordinates at zero from the top left. A missed witness invalidates the comparison. Compare the same passage on the replacement, following the limb if it moved.

Check the exit status and final count. Each marked picture lists every patch as left, top, width, height and pixel count. Inspect unexpected marks in the ordinary movie, including small patches beside larger ones. A collar opening can be intentional. Check cuffs against their posed edges. Compression can erase small marks or add colour noise. The scan locates visible skin. Judge the fit separately and use geometry checks for hidden intersections. Report any missed views or actions to the recipients.

Identify the body part before reporting a breach or changing the fit. A hand can pass in front of a belt. In a reverse throw, the lower edge of a suspected trouser opening belonged to the head.

Start from the **untagged** v13 movement file and the mesh worn in this replay. The tool handles the regular player and older files that supply both shader replacements. Repeat the suspect passage and keep lossless pictures alongside their ordinary partners.

```sh
python3 -I "$tool" skin-bone day.sub head.sub --mesh "$pack/fighter.mesh" --bone head
# Replay with THREE_SEN_PERF_SUB set to the absolute path of head.sub. Save the player log.
python3 -I "$tool" skin-bone day.sub head.sub --mesh "$pack/fighter.mesh" --bone head --log head.log
```

Use the colours only after log verification. Green marks skin with over 99% weight on the named bone. For `--bone hand_l` or `hand_r`, green is restricted to the hand region and cyan marks the rest of both hands. Magenta marks remaining skin. Check a known region on that fighter and follow the patch through adjacent pictures. Leave ambiguous pixels open. Keep this pass separate from `skin-scan`.

For an opening during movement, map the picture to the played tick from the capture. Check the most affected joint against its parent on the same input with the original fighter and the fitted one. For example, use both seats of a throw with `bgrip-p1.json` and `bgrip-p2.json` in each directory.

```sh
python3 -I "$HOME/projects/qq-workflows/tools/return_motion.py" travel OLD NEW bgrip \
  --joint shin_r --parent thigh_r --tick 138
```

Read the adjacent steps and peaks for both fighters. Here `shin_r` starts at the right knee and `thigh_r` at the hip. Subtraction removes hip translation and keeps rotation. If the motion is already present on the original, give Visuals the replay, seat, actor and ticks. Models keeps the fit check open. Isolate the motion change before assigning cause.

### Cloth over cloth

Skin can stay covered while trousers break through a jacket. On overlapping garments, mark the inner material in a second colour during the same diagnostic replay. Follow suspicious marks through the turn in both movies before adjusting lighting or folds. Check the intended openings, especially side vents.

```sh
python3 -I "$tool" skin-tag day.sub layers.sub --layer trousers
# Record layers.mp4 as above. Keep matching .log, .cam and .fit files beside each movie.
qq-job -- "$HOME/tmp/venv-cv/bin/python" -I "$tool" skin-scan layers.mp4 \
  --source day.sub --tag layers.sub --frames 266 --layer trousers \
  --ordinary day.mp4 --layer-witness 101 1135 609 > layers.jsonl
```

Replace the example witness with a pixel in the failing control. Omit it on the repair. The v13 scan keeps skin in magenta and lists changed red regions as `layer_patches`, excluding unchanged reds such as the HUD. Inspect small patches even when most of the selected garment is visible. Ordinary red cloth and compression can mask a change. Use `--layer jacket` in both commands to isolate jacket material. Two panels of the same material need distinct panel marks to tell which is showing.

## When to make a tool

Automate repeated setup. Give the artist quick access to the same camera, motion, light or crop on a new edit and leave the underlying controls available.
