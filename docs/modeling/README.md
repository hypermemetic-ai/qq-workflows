# Character modeling workflow

Start with the whole character. Open the owner's chosen reference, the last version they saw, and the editable source that produced it. Find out which features they liked. A rejected version can still contain a useful groom, camera fit, or rig. Write down the verdict at the scope it actually covered.

**What would someone see if this edit succeeded?** For “she looks tired,” inspect how the upper lid crosses the iris, the lower lid's thickness, the color under it, and the shadow from the brow. A modeler can distinguish these without asking the art director to translate “tired” into slider values. For “the jacket looks like a T-shirt,” compare the opening, silhouette and compression folds in a pose where the fabric has weight. A stronger wrinkle map alone cannot make a sleeve stand away from the arm.

For garment work, brief the [fitted garment on the moving body](blender-tools.md#editing-a-fitted-garment-in-motion). Play a new animation in the current outfit first. If it fits, carry it forward. If a pose exposes a fault, edit the whole garment on the posed wearer and let the rig reuse the edit. Use a [physical drape](form.md#before-fitting-a-sewn-garment) when the cut, fabric or supports leave the hang unknown. Call a change in how the cloth follows the body [a fix once its counterpose is in](review.md#a-rule-acts-in-every-pose). Integrate a part only on a blind look beside the shipped outfit in both game cameras, never a maker's figure; the assembled build gets the [outfit review](review.md). Reopen visible faults in their revealing views; isolate a suspect shading input on the packed garment.

| If the job is… | Start here |
| --- | --- |
| Reproduce a likeness, get eyes and lips to sit naturally, or diagnose flat skin | [Face, camera and materials](face.md) |
| Revise a haircut, body proportion, sleeve, fold or belt while keeping nearby work | [Groom, body and clothing](form.md) |
| Run the purchased FaceBuilder, Hair Tool or Garment Tool in Blender | [Commands, editable examples and checks](blender-tools.md) |
| Split work on an outfit between makers | [Assemble parallel garment changes](review.md#assemble-parallel-garment-changes) |
| Decide whether a worn outfit is ready to show | [Review the whole outfit in its intended poses](review.md#judging-the-assembled-outfit) |
| Decide what to show, record a rejection or turn repeated work into a tool | [Review, memory and automation](review.md) |

## How a revision moves

1. **Choose the reference for the question.** Identity art supplies the face. Footage of a well-rendered character supplies examples of how wet eyes and skin respond to light. A product photo can supply construction details. Keep their roles legible. Open the original images at enough resolution to see the relevant evidence.
2. **Set up the observation before editing.** Match camera perspective, pose and framing. Put the assembled character through the intended renderer. Keep an untouched control. Compare the head at portrait size and as part of the fighter. A correct landmark and an attractive whole face are separate observations.
3. **Find what owns the appearance.** Use the cheapest meaningful control. Turn off a color layer, hold the geometry still and move the light, take a cross-section, identify which guide owns a visible card, or show a garment without wrinkle maps. If two causes still fit the evidence, keep both live.
4. **Edit a source you can reopen.** Geometry, grooming guides, pattern panels and layered materials each carry different decisions. Save the change independently. Export it, render it, reopen it and make a second edit. Check untouched neighbors and movement in the delivered asset.
5. **Compare the whole result yourself.** If a change makes the character read worse, keep the record of what it taught you and continue from a better source. Use owner time for a meaningful candidate, a real artistic fork, or a resource decision. Only the owner's verdict confers acceptance.

When handing a revision to another modeler, give them the target, the editable control, a working render command, and the visible problem in one sentence. Ask them to read the pictures themselves before opening anyone’s proposed fix. The reviewer gets the target and comparison pictures. [Running an independent review](review.md#running-an-independent-review)

Project material belongs in the project's private notebook. Keep its entry point in a stable location outside temporary work folders. Include current references, verdicts, source versions, runnable commands, important dead ends and pointers to the evidence. Keep this public guide about transferable practice.
