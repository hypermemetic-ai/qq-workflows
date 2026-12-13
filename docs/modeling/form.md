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

### Heavy cotton in motion

Look for soft turns where fabric gathers or bears weight, and for sag where it hangs free. Use references to size the cut and check whether the finished drape is plausible. Let the posed body and fabric determine where each fold falls. A quiet, smooth panel is preferable to a field of sharp crinkles. Heavy-fabric settings and a doubled hem helped the edge keep its weight in motion.

When cotton looks like crumpled paper, inspect the mesh that actually settled. At roughly 40 mm between vertices, the cloth bent along the edges of flat facets. Smoothing those hinges onto the game surface left broad, blotchy dents. Changing the weave or stitching left the same folds underneath. Check [settle resolution and shape transfer](blender-tools.md#settling-sewn-cotton-with-zozo) first, then judge the [moving garment at playing size](review.md#reviewing-cotton-in-motion).
