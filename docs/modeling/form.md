# Groom, body and clothing

## Hair

Establish the cut on a scalp, sculpt or groom first. Study crown height, part, hairline, silhouette, major clumps and where they expose the face from all available sides. Curves and card profiles carry direction and cross-section. A cap carries coverage beneath the cards. Many short, layered ends can produce a different cut from long root-to-tip ribbons even with the same outline.

Keep an editable groom and test the actual edit loop. Select a lock, save an override, regenerate, reopen, and verify its neighbors. Procedural scatter can renumber every root when one row changes. Save roots or other stable identifiers when local art direction matters. A seeded color per card or guide makes a screenshot actionable. Inspect a full-size crop when a crest looks toothed or ends look blunt. Cards emerging through an upper layer can resemble a bad taper. Trace which card is visible before changing the tip.

Export the groom in the target engine's representation and test alpha coverage, direction of highlights, sorting and the angle where the cap becomes visible. Move the light and rotate the head. Check the reflection or other passes that the player actually sees. Reuse a prebuilt hairstyle when it already carries the desired cut and the source allows the next requested edit. [Hair Tool overview](https://joseconseco.github.io/HairTool_3_Documentation/overview)

## Body and garment

A heavyweight can look powerful through his bearing and the way the shoulders, trunk and legs carry his weight. A belted jacket shows the combined shape of the athlete, the cut and the folds. It leaves the waist underneath uncertain. If the build is in doubt, compare rough bodies in the same pose, kit and framing. See what the garment adds on the same body.

When a dressed character becomes the starting body, recover the editable figure from before the fit. Restoring hidden faces can expose a waist narrowed for a belt or an arm tucked inside a sleeve. Compare the positions and weights with the earlier body on the same rig. Carry forward intentional sculpting. Where the source is missing, reconstruct the affected volume before tailoring around it.

Try the pose and build together. A higher hip can open the knee while the planted foot still points the old way. A change at the shoulder can crowd the jaw and turn the palm. Check the profile and back. Separate the silhouette of the body from the space inside a sleeve, a rolled lapel or the squeeze of a belt. Use a close study to explain a difference, then put the change back on the whole figure.

For sewn clothing, keep the flat pattern, seam correspondence, grain direction, fabric and rest pose. Change the pattern when the opening itself needs recutting. Use a drape if its new hang is uncertain. For an existing sleeve that deforms poorly in reach, start with the [posed garment edit](blender-tools.md#editing-a-fitted-garment-in-motion). Check whether mirrored panels share a curve before making an asymmetric edit. Redraping can change vertex order. Carry weights by correspondence and test the actual motion, including return from full reach. When using an authored, fitted mesh, preserve the maker's cut and original folds as a comparison. A seam that needs to turn heavy cloth often needs a supporting cut and cloth volume. A painted line tests its placement only. [Garment Tool pattern operations](https://joseconseco.github.io/GarmentToolDocs/pattern_tools/) · [Weight transfer via inpainting](https://github.com/rin-23/RobustSkinWeightsTransferCode)

When fitting a garment to another body from one view, measure the original on its wearer at recognizable seams, cuffs and hem. Mark where the cloth bears weight, where it spans a hollow and where it hangs free. The picture constrains the visible cut. The garment itself supplies evidence about depth and ease on the unseen side. A jacket can match every width in front while its back clings to the spine. Inspect the side, back and a section through that hollow after the fit. Change a length or width across a panel smoothly enough to preserve its tailoring, then check its drape in motion.

Judge belts and folds at torso size as well as in detail. Separate belt path, cross-section and knot construction. Before simulating a closure, compare the narrowest gap at the final belt position with the thickness of the layers it must hold. Release any dressing grip on fabric the belt is about to sweep. Show the same motion under garment material and plain light to distinguish a deformation fault from a baked fold. Record where any pose corrective starts, peaks and releases. Geometric clearance and screen-space silhouette answer different questions.

### Before fitting a sewn garment

Pair the owner's words with the design and the fit they saw in a matching view. Put that comparison in the brief. “The shoulder bulges” leaves the direction open. Mark the shoulder crest on the design and the version they saw. If the line falls toward the collar in the design and down the arm in play, dropping it farther would widen the difference.

Identify the line before moving a panel. Compare a worn example with the maker's construction drawing and the flat pattern. Trace joins, reinforcement edges and rows of stitching separately. On the shown model, hide the stitching alone and highlight the sewn edges in the same pose and camera. If the line follows a reinforcement edge, moving the sleeve join may leave it untouched. If the intended look still has two plausible readings, show the alternatives side by side before cutting.

Answer construction questions in the next reply with the relevant photo or diagram beside the version in question. Say what each shows and what remains uncertain. For a knot, trace the belt over and under from another angle. A front view can hide a strap passing through itself.

Check which panels run continuously over the shoulder. A set-in sleeve and a T-cut can look similar under tension. On one jacket, releasing the grips lifted the collar and pulled a diagonal fold across the back. Extending the upper panel over the shoulder seated that collar. Test the pattern at rest when a correction depends on a grip.

For the fit at rest, choose front, side and back studio photos of the garment properly worn. Match the wearer's pose before judging the back and shoulders. Hands on hips draw cloth across the shoulder blades differently from arms hanging loose. Reserve competition and action photos for questions about movement or how a grip pulls the garment open.

Dress the model at rest as a wearer would. For a belted jacket, hold the ends, square the fronts, draw the belt and release the dressing grips. Track the same cloth points at the collar, shoulder or hem before and after release to measure what slips. When investigating how the physical drape changes with a pose, carry that released state forward by moving the body inside the running simulation. Dressing the model afresh in the action pose would erase the displacement the pose change is meant to reveal.

### Fitting at the baste

#### Draft for the wearer

Choose a draft suited to the intended movement, opening and construction. Keep the source and deliberate departures on the pattern. A colour change alone needs no refit.

**Measure the wearer at rest.** Record the body version, underlayers, pose and landmarks. For a jacket take a level chest, width across the blades, nape to waist and side neck over the bent elbow to the wrist. Note the arm angle. Compare a straight shoulder fold in its own position. Match endpoints, units, turns and seam allowances before resolving a discrepancy between chart and drawing. Flag any missing measure.

**Work the sample size, then substitute the wearer’s measures.** Compare finished sewing lines with the garment closed. Change one assumption at a time. A back that seems wide against the printed size may be narrow for this wearer. Try another plausible allowance before blaming the cut.

- A jacket measuring 124 cm across the open pieces at chest, excluding seam allowances, with 12 cm of overlap closes at 112 cm. Over a 96 cm chest that leaves 16 cm of ease. Mark its distribution front and back. How much serves the blades in reach? See how [a shirt draft separates yoke, pleat and cuff](https://bharatskills.gov.in/pdf/E_Books/CITS/431/English/Sewing%20technology%20%28Trade%20Practical%29%20-%20%28Volume%20-%202%29.pdf#page=274).
- For pull-on trousers take waist at wearing level, full seat, rise and inside leg. Can the narrowest released opening pass the seat? Mark the knee from the fork and check back from the hem.
- Trace a line where movement needs room. An insert replacing equal widths redirects seams without widening that line. A vent lets edges spread locally. A pleat releases fullness beyond its last fixed stitch. Watch the waistband, fork and knee through a high kick and return.

#### Read the first fitting

A **baste** holds the pieces together with temporary stitches so the cutter can let out a seam, mark a correction and try again. Work on a copy. Keep the approved outline, posture and intentional fullness in view. [Dege & Skinner’s fittings](https://dege-skinner.co.uk/bespoke-tailoring/tailoring-process/)

**Read the cut.** Follow the paper from neck to cuff. A shaped sleeve cap set into an armhole, a body extended over the shoulder to a straight sleeve join, and a sleeve cut in one with the body need [different alterations](https://www.bharatskills.gov.in/pdf/E_Books/CITS/432/English/Dress%20Making%20%28Trade%20Theory%29.pdf#page=236). Walk the pieces together by matching their stitching lines from notch to notch, excluding seam allowances. Account for any extra length deliberately eased into the shorter edge. Trace how the cloth turns over a doubled edge. Check which layers, grain directions and reinforcements the drape actually uses. A line on the pattern alone cannot establish how the simulated weave runs.

**Mark the fitting.** Draw the centre lines on the trial garment. Mark the lengthwise grain where known. Carry a [horizontal balance line](https://www.sarahveblen.com/sv-blog/how-to-make-a-mock-up) across adjoining pieces at their sewing lines, for example across the blades and around the chest. Follow the same marks on the worn cloth. Start at the neck and shoulders where the coat hangs. In a natural stance, read the levels, side seams and hem before chasing wrinkles. Check what the belt gathers. If the shoulder only breaks once the sleeve is attached, check [how the sleeve pulls on it](https://www.gutenberg.org/cache/epub/72835/pg72835-images.html#Page_126) before changing the shoulder slope. A raised arm can tip a level line. Compare rest, the intended action and the return.

**Find the cloth making the fold.** Chalk crest, trough and seam on the worn sample, then open it out. On a model section the fold from skin to visible surface. Trace each layer back to the flat piece and check the actual treatment on those faces. A sleeve can turn the front half over the arm. Softening the rear may move the crest indirectly while leaving the cloth that forms it untouched.

**Try one reversible change.** Choose the row that fits the cut. Keep everything else fixed and say what would disprove the alteration.

| What catches the eye | What to try at the fitting |
| --- | --- |
| Upright fold down the back | It could be [extra width in a fitted back](https://oaktrust.library.tamu.edu/server/api/core/bitstreams/e47c8215-15c6-4204-a8cc-2b7d3532a979/content#page=1) or room for the blades to spread. If the fold follows a seam, check how the real seam is built. Test that support at the same width. If width is still in doubt, baste a shallow lengthwise tuck clear of the seam on a fresh copy. Reject a smoother back that costs reach. |
| A fold runs across the back below the neck | Check front-to-back length. If the back hangs low, [pin a horizontal tuck](https://ocr.lib.ncsu.edu/ocr/ua/ua102_200-002-bx0009-001-017/ua102_200-002-bx0009-001-017.pdf#page=4) tapering away towards the armholes. If the waist mark already climbs at centre back, check for a shortage of length or width instead. |
| Cuff twists or sleeve piles up | Mark the underarm seam, elbow and cuff. In a [set-in sleeve](https://www.lambtontailoring.co.uk/wp-content/uploads/2018/04/6222TechManual2017final.pdf#page=17), test how the sleeve hangs at the wearer’s arm angle before rotating the cap. At a straight dropped join, check front and rear alignment and how much cloth sits above and below the arm. To test length alone, baste the cuff higher with its opening and fold depth preserved. Watch for wrist exposure at full reach. |
| The arm lifts the whole jacket | Look for tension under the arm as the hem rises. On a cut-on sleeve, try [releasing the underarm](https://sanweb.lib.msu.edu/DMC/Ag.%20Ext.%202007-Chelsie/PDF/e387.pdf#page=2) before proposing a gusset. Its [position affects movement](https://www.jstage.jst.go.jp/article/jhej1951/25/3/25_3_225/_article/-char/en). Folds at rest can be the price of that freedom. |

Read a local fold against the whole back. On one belted jacket the centre marks drew together in guard while the outer marks spread. Removing the apparent surplus could spend room needed at reach. In a different cut, [Carlstrom’s coat, diagrams 3–8](https://www.cuttersguide.com/pdf/Pattern-Guides-Male/every_day_alterations.pdf#page=10), fullness behind the armhole can come from too little length at centre back. Compare the balance marks before taking in the wrinkle.

A driven arm can finish the punch even in a coat that binds. Watch for cloth drawn tight across the blades, collar or hem dragged along, cuffs riding up and folds that fail to release on return. Show the trial beside the original at wearing size.

Keep an accepted seam finish in the construction notes. For an accepted cut change, transfer the chalk marks to the paper, smooth the new lines through the joins and match the stitching lines again. Refit without temporary help. For a [dobok](https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART002631087), judge its own opening, sleeve and belt through the wearer’s guard, reach and kick. Carry over the fitting technique and find the allowance on that wearer.

### Heavy cotton in motion

Look for soft turns where fabric gathers or bears weight, and for sag where it hangs free. Use references to size the cut and check whether the finished drape is plausible. Let the posed body and fabric determine where each fold falls. A quiet, smooth panel is preferable to a field of sharp crinkles. Heavy-fabric settings and a doubled hem helped the edge keep its weight in motion.

When cotton looks like crumpled paper, inspect the mesh that actually settled. At roughly 40 mm between vertices, the cloth bent along the edges of flat facets. Smoothing those hinges onto the game surface left broad, blotchy dents. Changing the weave or stitching left the same folds underneath. Check [settle resolution and shape transfer](blender-tools.md#settling-sewn-cotton-with-zozo) first, then judge the [moving garment at playing size](review.md#reviewing-cotton-in-motion).
