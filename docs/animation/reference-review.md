# From first viewing to a played comparison

## Before posing

Start with the agreed action, fixed choices and the exchange that could overturn the plan. [Trace the drawing](#which-drawing-is-this). For each comparison check that the relevant start, action and result are actually visible. If a cut hides the push off, the landing can still guide a pose. Leave support and timing across the cut open. For a question about different defenders, [vary the defender and keep the blow](#establish-the-motion).

Settle [Rule 6](rules.md) with Logic. [Run `card.py first-play`](#where-does-the-reach-come-from). Check clear miss travel against the ruling. [Match weight and footwork](#check-the-return) on the same hip and foot marks. For a new move or redraw follow [Pose to pose](#pose-to-pose).

## Replay

Check setup, [angles](#compare-across-angles) and in-betweens. [Test just in and out of range](#where-does-the-blow-land) in both seats. [Test stops and links](#between-blows). Reuse tracks. Recheck edits.

Mark peak. [Step in order](#frames-only) from [onset](#when-does-the-blow-register) to separation without effects (Rule 10, hit, counter, guard). Compare cover at touch, +1–4 and release. [Trace interrupts](#interrupting-a-move) including feet.

Model or stance edit? [Trace both returns](#changing-model-or-stance). Fix shared faults. Move, stance or contact edit? [Test stop and each input from one close guard](#entering-and-leaving-guard). [Trace cloth width through return](../../tools/cloth_section.py).

## Delivery

Before sharing play, [test preview rules](#between-blows) and run [return_motion.py](#check-the-return) both seats, all outcomes. Compare first inputs against waiting. Fix shuffles and resets.

At 1× check [effect before trail](#what-registers-at-contact) and audio. [Map contacts](#which-pictures-survived-the-cut). Keep even spacing. Match player, flags, fit and HUD (`preview_source.py`). [Match probe joints](#changing-model-or-stance).

## The finished exchange

Give the exact take [one fresh look](../creative-review.md) against the intent, reference and chosen poses. Watch both fighters together at play size first. Does the action read at speed, including who takes the load and who can move next? Compare hit and guard from approach. Follow both fighters’ footing, posture and clothing through links and recovery. Point to what, if anything, merits changing. Name the viewing method. [Frames alone](#frames-only) leave pace open.

## Which drawing is this?

For timing, check the reference in the 3SEN checkout’s `openspec/visuals.md`. Compare the dated ruling for this fighter and outcome with loaded rules and tests.

When a move comes up in the owner’s order, identify the take that supplies the action. Record the source, the model that drew it and the chosen reference in the move notebook. Check the original keys against the take in play. A recent guard transfer, retiming or new reaction can leave the entire strike intact. Trace an unknown source before claiming a redraw.

For an inherited pre-6.3 drawing, start again from the chosen reference. Keep the approved decisions, test inputs and old take for comparison. If the owner wants to choose between references, show those performances together before drawing. Label any old take used to diagnose a problem.

Separate the gameplay decision from what the drawing can do. For example, keep the agreed first free tick. On the new motion, measure where the foot is on that tick, follow it through the plant and try the first reply in both seats. A previous clearance measurement belongs to the take that produced it. If the new motion conflicts with the rule, show Logic the replay and the cost of changing either.

## Reaction windows

For each game record the cue, last successful input, first failed input and clock rate. Subtract picture numbers before converting to milliseconds. Keep impact and an earlier tell on separate lines. A spark may appear before the player can tell hit from block.

Run [reaction_window.py](../../tools/reaction_window.py) with each game's rate, impact and last input. For example, `python3 tools/reaction_window.py --game 120 28 52 --reference 60 14 29 --early-ms 100` gives 200 and 250 ms from impact. Assuming a cue 100 ms earlier in both gives 300 and 350 ms. Label an assumed cue or a cutoff borrowed from another platform.

Keep the gross comparison. Model delay only with matching endpoints, such as button to visible picture on both setups. Give each source and say which values are budgets. With `--delay-ms GAME REFERENCE` the worksheet deducts each delay once. A budget and a measurement on different hardware cannot establish a speed advantage.

## Pose to pose

For a new move or redraw, narrow the decisions at each pass while keeping the whole exchange in view. Visuals keeps one artist on both fighters from entry through the next playable action. Run independent, authorized moves in parallel. Keep the owner’s order for decisions. Keep a shared approach together until an input, contact or other event can change it.

### 1. Set the timed keys with the owner

Logic and Visuals agree what the player should see, what beats what and why. Logic marks the fixed and provisional numbers on the same clock. Include starting range, travel, reach, contact, each fighter’s first free input and the exchanges that would disprove the idea. Use the existing beat sheet and move notes.

Visuals poses both fighters from the actual entry. Pick the moments that describe the action, including changes of support, load, release and readiness. Show the owner a stepped sequence at game timing and readable stills in the play camera. Show requested alternatives together, keeping other choices fixed. Ask about the consequential choice with a recommendation and its cost. Wait for the owner’s choice on these keys before developing the connections. Approval settles the intended poses. The owner still judges the finished move in play.

### 2. Work out the connections

Turn the keys into one rough performance. Draw the breakdowns that explain the path between poses. Which foot carries the weight? What drives, resists, follows and stops? Space the poses to show the acceleration and release. Play both fighters together at 1× from each side. Can you see the intended force, rhythm and balance through recovery? Check the first legal interruptions, stops and continuations with Logic. Try the original counterexample again on the changed movement.

For example, a palm touching a sleeve could be a tap or a sustained push. Show the approach, where the forearm takes the load, how the receiver yields and when the striker can let go. What carries each body into its next action? Compare a stop after the first blow with the continuation from the same start. The next input can’t explain an earlier movement.

Fix weak connections here. If a connection would break a chosen pose or rule, show the affected passage and the cost of each remedy to the lead. Reopen only the conflicting decision with its maker. Keep independent work moving. A stepped sequence alone leaves pace open. Use the [frames-only procedure](#frames-only) if necessary and say what still needs judging at speed.

### 3. Finish and verify

Preserve the working rough. Refine arcs, anatomy, spacing, weight, clothing and contact. Watch both bodies through each handoff. Compare the played result with the keys and rough, then check the full move under the [animation rules](rules.md) and give one fresh reviewer the finished take. A preview settles only the question shown.

**On resuming or correcting work**, carry the chosen keys, current rough or take, exact input and next unresolved test in the move notes and brief. Reuse the same artist when available. A replacement continues from those artifacts. A local repair starts at the affected pass. Keep accepted work and recheck what depends on the edit. A measurement, reference request or unchanged replay can proceed directly.

## Establish the motion

What should the comparison settle? If the owner wants to see it, share the matched plays before choosing a pose. Give the reviewer the same comparison. Keep any cases still missing in the brief.

For example, two views of one defender can reveal which wrist crosses. To see whether other fighters cross their wrists, line up different defenders taking the same blow. Show the starting guards, contact and recovery together. Which movements recur despite the different starts? Check each requested height separately. A mid alone leaves the high and low open.

When the question is how quickly a guard closes, aligning on the finished guard hides the answer. Mark the incoming contact independently in each take. If a sleeve hides the meeting point, keep the earliest and latest plausible pictures and try both alignments. A spark can help locate the interval. It can also lead or lag the touch.

For Ju’s blocks, finish reaching into cover by first touch. The force can move the defender. The hands should already protect the target as it moves. Check the blow against the forearms through the hold. A stationary arm can still let a fist pass through it.

At each height and from both sides, put the outgoing exchange beside both native defenders. Step from the last open pose through touch and each of the next four displayed pictures, then through the hold and gradual release. Follow the wrists and elbows relative to the face and trunk, or the leg on a low. Where do they finish finding cover? Try the opposite side and effects off for an obscured catch. Overlapping sleeves alone cannot establish a wrist crossing. Return to 1× with the usual effects to judge the snap and weight.

When setting the goal, distinguish a request to study guards from a request to apply the findings. For the latter, carry every requested height into the playable comparison. If the first revision tackles only mid, keep high and low open. For each, say what changed in play or why the original already works. With only ordered pictures, report the sequence and leave the impression at speed open.

Use the actual performance, including the entry and the return. Match the recorded side and identify both actors through turns and overlaps. Check facing with the project’s beat sheet and played rows. A reverse angle of a different action cannot resolve an obscured limb. A floor mark can distinguish a tracking camera from a sliding foot.

Keep the input clock for responsiveness. Align on a shared event for shape. Compare the same elapsed time on each side, keeping the original frame numbers. A different starting guard can make a copied preparation look like an extra move.

Before judging a hit against guard, find the first input or state that separates the takes. If both defenders cover until one drops guard at contact, keep that example for a late switch. To judge an exposed approach, play one. Check what each defender is doing before the blow arrives. Match the attack and account for any change in spacing.

On the outgoing cut, follow one fighter at a time. Between blows, which foot carries the hips as the other knee bends or straightens? Follow the feet, head and clothing into the next action and back to rest. A planted toe alone cannot answer that question. Compare with the same beat on another outcome.

Locate a warning by fighter, action and displayed interval. If the scan starts at the second impact, check the lead-in separately. Show how the flagged step works in consecutive pictures or keep that beat open. Revisit the changed interval on the final take even if an earlier version passed review.

### Frames only?

Start with the whole exchange and reference in order at playing size, including the return. Follow both fighters before looking at details. If the viewer receives sampled pictures, even at 60 per second, name that limit. A 1× export establishes the intended pace. Only continuous viewing can settle how that pace feels.

Use consecutive displayed pictures around a disputed change. Map them to [the played ticks](#which-pictures-survived-the-cut), including repeats and omitted ticks. Compare the previous take or reference over the same elapsed time. For a return, [trace both fighters](#check-the-return) through waiting, then check the first reply and a delayed one separately. Compare a fast reply with that action from rest. For [cloth](#changing-model-or-stance) or [effects](#what-registers-at-contact), use the actual framing and the matching control.

Fix visible faults and rerun the affected comparisons. Say what changed and which impression at speed remains unverified. Keep that question with the take. A clean trace or a second set of samples cannot answer it.

### Which pictures survived the cut?

For each segment cut from a 120 Hz game recording, get the contact ticks from the played exchange. Use the matching camera log. A game tick can occupy several recorded pictures. Mark the first one. Keep a regular 60 fps rhythm for playback.

Have the exporter call [contact_cut.py](../../tools/contact_cut.py) when it chooses pictures. Save its map with the cut. For a 118-picture segment starting at source index 18, focused on tick 80, run

```sh
python3 -I tools/contact_cut.py walk.cam --start 18 --count 118 \
  --contacts 80 96 135 --focus 80 > walk.json
```

Use the returned FFmpeg `filter` before scaling or joining segments. Set the output rate to `-r 60`. In Python, `plan(camera, start, count, contacts, focus=80)` returns the same map. For a custom sampler call `check_selection(cut, indices)` with the actual zero-based source indices. For an existing regular cut, pass `--phase 0` or `--phase 1` instead of a focus to check which half of each pair it kept.

Here the first two contacts appear exactly at output indices 30 and 38. The third first appears at 58 on tick 136. Its onset at 135 is in `omitted`. For each omitted touch under review, supply a separate view focused there or step the original pictures. Swapping just one picture makes the surrounding intervals uneven. Keep audio on the original event clock (`event60` in sixtieths of a second). A positive `picture_minus_event_ms` means the picture starts later than the event.

Set the page zero from `marker` plus any preceding segments or padding. A null marker means the cut skipped that onset, even if a held copy of the same game tick appears. Decode the linked file at the marker and either side. Compare to the source and check each pane. A full string and a close-up on the same page may keep different pictures. If the complaint concerns playback, also check what the game actually showed at that rate before changing the drawing.

### Compare across angles

What would make you change your reading of the action? A lead foot can land on time in both takes. Look at the trailing foot, hips and free arm together as the shoulders turn. Does the fighter arrive balanced or still lunging? Try a view that exposes the difference.

Look in the move notebook for the existing reconstruction. Combine complementary views of the same action, keeping distinct performances labelled and incompatible takes separate. Check the fit against a view left out of the solve where possible. A new projection of the fit adds no independent evidence. Keep hidden or disputed depth open.

Match the opening once for scale and position. Project each played revision beside the same reference through those cameras. Let both run through recovery without realigning them. Scrub through any join with reused motion. A different guard can change where the hand ends up. What explains how it gets there?

### Where does the reach come from?

At the first playable strike, run `card.py first-play MOVE --action ACTION --hit HIT.json --guarded BLOCK.json --miss CLEAR.json` on matching rows from each seat. Repeat when the rules change. Compare peak advance with the ground kept at first Stand, both measured from the tick before the action. The card shows the second distance when it differs at whole millimetres. Check a stopped string separately.

The command flags a [Rule 6](rules.md) timing mismatch with exit 3. Hit and block should release the attacker together. A miss can add up to ten ticks. Exit 2 means the comparison is incomplete. Exit 0 covers only that timing estimate. The full diagnostic card still reports whether it collected usable evidence.

Try fresh inputs on the last locked and first free ticks and watch the immediate follow-up. A private trial can isolate a conflict. Keep a confirmed conflict out of review until fixed or the owner grants a specific exception. Equal durations alone cannot tell you whether the drawing or the transition works.

Before drawing, match the dated decision to the fighter and outcome it covers. A ruling on whether the defender can step clear says nothing about where the attacker finishes a miss. Compare the loaded rule and what the test expects with the played positions in both seats. If they disagree, send Logic the ruling, test and replay. Keep the conflict in the move notes until they agree. Preserve the original failure and check any other behaviour the test protected.

How much ground should this blow cover? Check which values are provisional in the rules the player loads. An eased step makes up the distance between the strike’s standing reach against guard and its declared reach. A drawn step supplies its own travel.

Compare neighbouring moves with the matching simulation’s `rules_json` reader. Set `READER` to that executable and `RULES` to the player’s rules file. The columns give the move, declared reach and full step in mm, step duration in ticks and first active tick. The table includes moves the current inputs may never trigger.

```sh
"$READER" --rules "$RULES" | jq -er '
  . as $r | .moves | to_entries[] | select(.value.first_active) |
  [.key, (($r.sections[.key].reach | numbers) / 10 // "drawn"),
   ((.value.travel | add // 0) / 10), (.value.travel | length), .value.first_active] | @tsv'
```

Check actual ground travel in play. In a string, stop after the preceding blow, then continue from the same opening. Measure what the next blow adds on an unobstructed miss in both seats. If the step changes the character of the move, show Logic where the tradeoff starts. Vary only the disputed rule and try spacings on either side of the last contact. Which follow-ups still reach?

Two punches can put the fist in the same place on the same beat. Scrub both seats from the step through withdrawal. At the widest step, how do the knee and hips take the weight? At delivery, how much comes from the body travelling, the shoulder coming round and the arm opening?

On Ju’s jab, if the front leg locks to make the distance and the punching shoulder catches up as the hand comes back, rework the delivery. Check the shoulder against both the floor and the hips. When the hand drives on with it, you may be seeing a purposeful follow-through. Compare the full stroke on a clear miss with what happens in close. Use the side for travel and the overhead for turn.

For a single jab, the replay card locates the widest step and the largest later shoulder advance relative to the hips. It also finds where the shoulder and returning wrist travel in opposite directions. Match the ticks to displayed pictures, including holds. Try the comparison on a rejected take without supplying the fault’s location. Can it distinguish a good take with similar travel?

### Where does the blow land?

On each side, vary only the spacing to find the farthest connection and nearest miss. Confirm the outcomes in play. With effects off, follow both through separation. Does the miss clear the body and clothing? Does the same swing still reach on contact? Take a conflict to Logic with both replays before changing the drawing to suit the ruling.

Check the surface the player draws. Record the fit, active material and face indices with the result. Reject a mismatched selection before measuring. The same mesh file can contain retired toes. Follow the draw indices to the vertices instead of taking the first vertices in the file. Check exposed skin and clothing separately.

Compare the same strike on hit, counter and block in both seats. Keep a clear miss for the full stroke. With effects off, step every tick from just before contact until the fighters separate. What meets the blow, and is the striking surface still moving into it at contact? Follow the striking limb and the receiver through the fold. A foot can disappear behind a sleeve at touch and emerge through the back two ticks later. If one body hides the other, turn the camera around on the same replay. Match the player and game tick, including repeats during slowdown. When depth is hard to see or the outcomes share a reach correction, check the same ticks from above. Room for a raised guard can leave daylight on an ordinary hit.

Use the contact card on each replay with contact. For example, `python3 card.py contact hit.json --action Knee --striker shin_r --struck chest`. Pick landmarks for the actual target and keep them fixed across revisions. The distances locate differences. Judge the surfaces in the matched views. Check the drawing and any runtime adjustment across distances before changing the path. Restore effects for the check at game speed. A rising knee can move back while still driving up. Check its travel toward the part it strikes. After a correction meant for one outcome, compare the others with their original takes too.

### Short on block

The gloves can meet because the guard reaches out and cuts the punch short. On block the card shows how far each reaches from its own body. Where does play first depart from the drawing? Follow the delivery and the defender’s brace through release. Does the guard take the force?

To isolate a correction, replay the same drawing, inputs and spacing with it off and on. Check both seats. Trace the attacker’s reach limit as well as the defender’s cover. If either is shared, try another move on that path and one outside it. A separately drawn block can use different fitting.

### Between blows

When reach or timing changes, run the affected design tests unchanged on the simulation and rules used for the take. If a clock check stops a test early, keep the failure and replay the promised response separately. For example, try stepping back and backdashing on the first free tick after the second blow hits or is blocked. Confirm each action actually started on that tick and check the outcome on both seats. Resolve conflicts with Logic before review.

Compare stopping with continuing. A detour through guard can make the next blow feel late despite identical contact times. When the opening changes, which blow can score first? Pair the promised continuation with the nearest case that rules it out. Check both seats actually ran.

If guard becomes available mid-string, start the receiver trace before that change. Use `reaction_entry.py --before N` to include the preceding N steps. Separate a catch-up in empty space from a sharp response at contact. Check the impact itself for a jump from the wrong starting pose.

For punches, follow both hands as the shoulders trade places. Does the next fist come through with its shoulder or get left behind? Scrub back from withdrawal to see how the arm found its line. A fist can reach the right height while its shoulder sinks. Judge the line against the intended target. A rising mid can stay below the shoulder.

To isolate a disputed exchange, run [strike_link.py](../../tools/strike_link.py) on saved game rows from each seat. For example, `python3 -I tools/strike_link.py PLAY.json r 20 40 54 --stop STOP.json` follows the right arm from the first contact through the next and into withdrawal. Use the actual ticks, counting the first input as 1. For a miss mark the intended beats with `--marks`. Find the passage where the shoulder gains most on the fist and watch it on the displayed clock, including holds. Elbow angle alone misses the direction of the fold.

### Before driving a rig from fitted landmarks

Check the original pictures for repeats, gaps, camera shake and hit-stop. A joint moving across a repeated picture is fit drift. Preserve real changes of direction on their frames. Where the fit loses a fast or hidden limb, look for another view or leave the depth uncertain. A reconstruction can help with staging. The footage decides what reads.

## Revise a passage

The artist chooses how to draw it. A frame in which a hand misses can reflect the other fighter’s travel. Look at the exchange before locking one actor or part.

If the same problem survives local fixes, question what you held fixed. In a matched overlay, does the fist pass the elbow at the same point in the step? Trace the first difference from the reference through the authored keys to play. Keep deliberate differences in guard and the game clock in view.

### When does the blow register?

Watch the exchange without impact effects. Can you see what hit what, and how it gave way? A guard can brace early. A fighter interrupted mid-stride may still travel forward as the head recoils. If the receiver pulls clear before the blow lands, or you can only tell they were hit by what happens later, the opening needs work.

Line up the played contact with the reference’s visible contact. Step from just before it through the next two pictures that advance the action. Keep held pictures in elapsed time. Use the rule card to check what changed on the contact tick itself, separating the struck part’s motion from the hips’ travel. A small change in the numbers can still be invisible at game speed.

### Interrupting a move

Play the strike into each move the reaction can interrupt, from both seats. Catch a step early and late if the supporting foot changes. For a string, locate the blow that actually interrupts. Record which entries you covered and which remain unseen.

Start the joint comparison one step before impact. Include the change **into** the first reaction pose and follow each tick until the incoming movement has handed over. The rule card shows both feet separately and points to abrupt changes across the body. A gap alone misses two feet shifting together.

Watch the flagged moment in play. Does the planted foot hold until it gives up the weight? Can you follow the other foot through its step? A high hit can snap the head back while the legs keep moving. The late-recovery limit in rule 7 applies to a different phase.

### What registers at contact?

For a hit, counter or block effect, play each choice in the outgoing match view at normal size and speed. Before pointing out the cue or asking for a preference, ask what caught the eye and when. Could the viewer pick out the contact itself, only the trail, or neither? Can they still follow the fighters?

If visibility is uncertain, step through every displayed picture around contact beside a similar reference. Mark how long the defining flash, stroke or spray stands out in each, separately from its fading debris. Count holds in elapsed time and skip ticks the player never shows. A sampled grid can land on the brightest instant or miss the entire flash.

Test a suspected cause in isolation. For duration, keep peak brightness, action, framing and sound fixed and replay at 1×. Check against light and dark backgrounds. Frame counts describe exposure. They cannot tell you what someone noticed.

For a reel with combat sound, identify the game revision supplying the mix. Capture its audio or replay the recorded events through its mixer, preserving stage, variation order, resets and contact times between pictures. Rebuild cached audio when the bank or mixer changes. Label deliberate historical comparisons.

Decode the file behind the link. At each hit, counter, block or miss, compare the onset, take and level with the same passage from the named game. Get that reference independently of the exporter's cached assets. For overlapping cues compare the mixed passage. Try a retired or wrong take as a control. If it matches too, the check cannot tell them apart. When repairing sound alone, verify the video stream and timing stayed fixed.

### When the timing works but the action reads wrong

Which part of the movement catches your eye? Compare the shape and rhythm around that moment with the reference. A straight jab can reach its target with the elbow still tucked low. On a clean miss, look at the line from shoulder to fist. It can stay long as the hand starts home. A knee strike needs a different silhouette. The folded shin keeps it from reading as a kick.

If the film skips the peak, use the exact game tick to distinguish a missing picture from a weak pose. Judge the result at the cadence the player sees. A step and an elbow angle can both improve while the gesture still fails.

Would the regression test catch the original fault in that outcome without ruling out a convincing alternative?

### Changing model or stance

Before capture, pin the current [handoff](../modeling/review.md#the-inexpensive-handoff) for this action. A newer direct handoff can precede the shared link. Check that it includes the motion corrections in use. Keep the working pair intact while Models resolves a missing correction. Record the version and any deliberate override with the replay.

For a v13 moving kit, run [preview_source.py](../../tools/preview_source.py) with the actual player, `--dev` directory and current integrated `gold_hud.wgsl`. Supply the exact mesh directory, land file and movement substitution planned for the capture. Before sharing, check the latest applicable handoff again and compare the raw clips used in the outgoing cut with the saved plan.

```sh
python3 -I tools/preview_source.py "$kit" "$player" "$dev" "$hud" --light day --plan "$mesh" "$land" "$sub"
python3 -I tools/preview_source.py "$kit" "$player" "$dev" "$hud" --light day --clip "$raw"
```

Keep both outputs. The second command reads the sibling player log. It needs absolute paths and the original files unchanged. Exit 2 means missing or ambiguous evidence. Exit 3 identifies differences. A shoulder trial can change only the substitution. Trace differences before reusing a take. Refresh outdated inputs for a current view and label older controls. Send Models any remaining fit fault with the exact pair and unmasked frame.

When reproducing an approved reaction, add `--match "$chosen"` to the clip check. Use the original capture’s `.command` file for the same replay and seat. A matching outfit can still play an older block. Keep the new recording’s `.command` beside its movie and log. Each receipt needs the actual argument list (`cmd`), effective `JU_` and `THREE_SEN_` settings (`env`) and SHA-256 digests by absolute path (`sha`) for player, replay, guard, rules, mesh, light and motion. Capture these at launch. Omitted switches on both sides are invisible to the check.

Exit 0 establishes agreement on the checked files and the presence of the HUD shader in the player. Compare the actual bars and round markers with current play in the same mode. A matching shader alone cannot establish which settings, masks or layout reached the screen.

Using a separate movement probe? Check the player build, switches and mesh each process actually loaded. Match actor and tick in the recorded pose and probe rows. Compare the affected joints through the move in both seats. If they disagree, fix the pairing before judging the move. A probe using the default body once put the knee 45 mm from its recorded position.

If a fitted garment changes shape, follow the [same cloth through the action and back](../modeling/review.md#does-the-garment-change-size). Visuals checks when the movement correction engages and releases. Models checks the cut, binding and clearance. Compare the same poses with the correction isolated before assigning the repair. Keep both checks on the combined take.

Which parts of the old stance did the move borrow? Compare the two guards and find where the changed joints still follow the old keys. Include both fighters and shared reactions. Check the landing and the fold. The final key can be right while a hand folds to the old guard and reaches out again.

Follow each path in play through contact corrections, gaze tracking and the blend to idle. Where does the hand turn relative to the guard it actually reaches? A point-blank block can stop it short of guard, so moving forward can be the direct way home.

Before showing the transfer, trace relevant failing checks to the setup, instant and visible consequence. A failure in both builds can predate the edit and still spoil the result. A crowded block and a walk-in hit can share a symptom for different reasons. Reproduce the disputed passage itself. Fix a material fault before recommending the transfer. An explicitly requested diagnostic can show the fault.

### Entering and leaving guard

When a move, stance or contact adjustment changes, replay the walk into guard in both seats. From the same settled pose, vary only the first input. Include the affected move and every other available exit. Repeat at ordinary range. Visuals owns the played transition.

Use paired 120 Hz game rows named `NAME-p1.json` and `NAME-p2.json` in each directory. Mark the first press with `@`. These commands compare a stop and seven first inputs.

```sh
python3 -I tools/return_motion.py entry OLD NEW --stop approach
python3 -I tools/return_motion.py entry OLD NEW --fork jab Jab --fork walk WalkForward \
  --fork back WalkBack --fork two 2 --fork throw Throw --fork kick Kick --fork duck Crouch
```

Check both fighters at the join and through the next five ticks. Exit 2 means incomplete or mismatched evidence. Exit 3 marks increased first steps or larger or displaced peaks to inspect in play. A sharp contact can be intentional. Exit 0 covers only the listed paths and can still leave an inherited snap.

### Check the return

Before drawing, name any planned step, pivot or slide and what it does. For inherited motion, run the same check on the chosen base. Compare new and inherited flags separately. An old fault can still spoil the take.

At first play, mark which foot takes the weight, when the other lifts and where each lands in the reference. Follow both fighters’ weight through impact to guard in both seats on each outcome. If the reference steps through and the game hops, resolve the difference before refining contact. For a jump or throw, compare the takeoff and landing. Mark obscured or missing views as unknown.

At plant, contact and return, compare the hip midpoint to the same landmark on the supporting foot. Measure forward and sideways in the fighter’s starting direction in both seats. If only joints match, use ankle to ankle. With heel and toe on both sides, compare their midpoint and foot heading together. A pivot can put the hips over the same point with a different stance. Mark estimates and check the views before changing the pose.

Match played joints and foot transforms by fighter and game tick. Slowdown can repeat a tick. Check the repeats agree before using one.

Run [return_motion.py](../../tools/return_motion.py) on the first playable strike and again on the outgoing 120 Hz rows after changes. Pair the hit, guard and miss by attacking seat. Use the final action name and its one-based first active tick from the same rules. For example, if the last action is active from its sixteenth tick, run

```sh
python3 -IB tools/return_motion.py --action Shove --miss-active 16 \
  --hit hit-p1.json hit-p2.json --guarded block-p1.json block-p2.json \
  --miss miss-p1.json miss-p2.json --extra hit counter-p1.json counter-p2.json \
  --extra miss turn-p1.json turn-p2.json
```

Repeat `--extra OUTCOME P1 P2` for each additional route, including misses against a sidestep. Use a separate set for a string stopped earlier. Match the rows to the cut, played mesh and inputs. The same directory can contain different builds. Record an uninterrupted return through at least 40 quiet guard ticks. Save the log with the rows and name any untested outcome.

At each exit, compare waiting with each legal first input from the same played history. Check each fighter on their own first free tick in both seats. Use the input trace to confirm the tick. For example, if the blocker can act at g120, run

```sh
python3 -IB tools/return_motion.py handoff --body b --tick 120 \
  --wait guard-p1.json guard-p2.json \
  --start WalkForward walk-p1.json walk-p2.json --start Jab jab-p1.json jab-p2.json
```

Use `a` for the attacker. Repeat `--start` for other actions. The waiting take must enter Stand and the named reply must start on that tick. Report untested branches. Check the printed ankle steps and their separation from waiting, even with both soles down. Exit 3 flags a foot moving over 10 mm and ending over 10 mm from waiting with game position fixed, or both feet doing so even in motion. Inspect the weight transfer through the next plant. Keep a deliberate step. Fix a reset to different foot marks. A delayed input or a return that skips Stand needs a separate trace.

Recheck [the catch](#establish-the-motion) and release together after either changes. Mark full cover, when the hands part and how they settle with the body. Match crouch release separately. Check that the clip includes the rise. A guard can open too quickly even below the one-tick limit in rule 7.

Read the traces even on exit 0.

* **Feet.** From just before the marked press, each span names the soles within 3 mm of the floor. L and R are anatomical sides. LR means both. For each `clear` span, check the lower sole’s peak and the frames on either side against the reference. A gap can be intentional. Proximity alone cannot show which leg bears weight. Check the hips and knees too.
* **Swing.** Check both fighters from contact or first active tick. `away from plant` marks an airborne ankle that closes on its next floor position, moves away and closes again by over 10 mm each way. Compare the change in that gap with the ankle, pelvis and game position (`place`) displacements in the floor plane. A wide arc can increase the gap too. Step the named ticks against the reference before changing the motion. A second lift after landing has its own check.
* **Cover.** For each block from the marked press in a guarded take, read ticks −2 through +8 around the award, clipped at the recording start or next impact. Each wrist and elbow shows its rise relative to the head and its 3D displacement relative to the head and chest, all from tick 0. These remove translation but include rotation. Look up the ticks actually displayed in the clip, including holds. The award, first visible touch and first flash can differ.
* **Release.** For the last block, read world travel of both hands and the pelvis in six-tick groups from +1 until the quiet sample. The last group can be shorter. Peaks give the largest displacement over one and two ticks, starting with the step into +8. Two-tick windows slide across every tick.

If the catch was meant to stay unchanged, append `--guard-control old/block-p1.json old/block-p2.json` for each guarded pair in order. Match inputs, both action clocks and the full −2 to +8 window. Exit 3 also flags a changed arm position relative to head or chest, including at touch, to the nearest tenth of a millimetre. Check the named tick and its neighbours. Two takes can share the same late lift. Judge both against the reference pictures.

* **Exit 2** means evidence is missing or inconsistent. Restore the missing comparison.
* **Exit 3** locates a possible correction. Step through the named ticks, including the approach. Did a foot move again on the same support? Did an arm or knee restart while the trunk was quiet? For a balance step, show how the hips travel over the supporting foot and where the other foot catches the weight. Keep purposeful motion with that evidence. Repair unexplained changes and rerun before showing.
* **Exit 0** means no cue fired. Watch the whole return at speed or use the [frame comparison](#frames-only). Joint centres cannot establish weight or reveal every heel roll.

At guard entry, a surge marks the pelvis and chest moving together more than twice as far in six ticks as in the neighbouring windows or idle, each over 6 mm with both feet down. Check for a second rise that a wrist measured relative to the chest can hide. After control returns, a change of support with both soles above the 3 mm floor band marks a possible unsupported step. Check the actual transfer or intended flight. Keep a sharp impact separate from the return.

The scan follows individual ankles over the floor, both soles through landing, knees near touchdown and limb paths against the fighter’s own idle. A miss starts at first active. A walking opponent gets to finish the step. Check control and the drawn guard independently of the first standing tick. The thresholds locate review frames and do not change the [motion rules](rules.md).

### When the owner names how something moves

Hold on to the owner’s words and compare the disputed passage in context. A hand can get back on time by taking a conspicuous detour. Matched details across that interval show the route. Replay the whole to judge whether it matters.

For a suspected jolt, use the played rows to locate the instant. Separate travel over the floor from motion relative to the pelvis. Compare direction and distance at the same scale and elapsed time against readable footage. Both a strike and its reaction can be genuinely abrupt. A speed flag alone cannot distinguish either from a pop.

When a clothing report points to a joint, [compare its travel against its parent](../modeling/review.md#visible-skin-in-motion) on the original and fitted fighters. Use the same replay through the whole move, including throws. Return the paired ticks to Models.

For a snap into guard, follow the uninterrupted replay into idle. Compare when each fighter looks ready, when control returns and when the drawing changes. A cut on the first legal input answers the separate question of interruptibility. The [rule card](rules.md#the-rule-card) can locate these frames.

## Decide what to show

Give the reviewer the whole exchange. An unchanged part can still break it. Ask what the next player will see before explaining the change. The lead checks the original complaint again on the outgoing cut.

Use [one fresh look](../creative-review.md) on finished work. Keep the playable comparison on the owner’s page. Give each take room to finish and label anything borrowed, unfinished or missing. For restricted assets use an approved local view or a permitted stand-in checked for the same motion, timing and framing. Keep project release checks tied to the actual build and replay. A requested existing clip needs only its identity and known state.
