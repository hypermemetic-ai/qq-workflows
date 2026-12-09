# Cascadeur in the animation workflow

A move is made and corrected in the editor. The project's code sits around it for two jobs. It measures what the editor can't judge, such as the game's timing, reach and contacts. It also gives an agent numbers where a person would look at the viewport. Neither replaces the other: work out what the editor solves, what it solves only for someone at the window, and what stays code.

## Driving the editor as an agent

- **Batch.** `cascadeur -c '...'` runs one script and exits; the round-trip example below uses it. Run it on a private display, never one a person is using.
- **The editor's script server** (2026.3). Start the editor with `CASCADEUR_MCP_AUTOSTART=1`. It listens on `127.0.0.1:8765` (`CASCADEUR_MCP_PORT` changes it). Use MCP at `/mcp` or plain `POST /run`. A script that outlives its timeout keeps running and is fetched by job id. Read the agent guide shipped with it (`resources/scripts/python/scripts/mcp/script_server/docs/`: guide, operations, traps) before writing calls. `Scripts → MCP → Register MCP` rewrites the agent clients' user config, so on a shared machine talk to the port instead.
- **Tools act on a selection.** Select one character's points and the frames, then `app.get_action_manager().call_action(KEY)`. `list_names('actions')` lists the keys of the running build. An unknown key does nothing and leaves only a log line, so read the log after the first call of each.
- **Window-only controls.** A toolbar button without a key, a modal dialog or a Settings Window switch can be pressed from a script inside the editor, through its bundled PySide6: find the dialog by its texts and the button by its label. A modal dialog holds every later script until it is answered. Never grab the screen; render with `RenderToFile` when a person needs a picture.

[Python API](https://cascadeur.com/python-api/) · [action keys](https://cascadeur.com/help/category/301). The installed stubs can disagree with the running binding. On 2026.3, `add_stacked_layer()` needed a boolean the stub omits. Record the call that worked.

## When making or correcting a move

| The change | Use | Check afterwards |
| --- | --- | --- |
| A pose sketch from one clip of one person | [Video Mocap](https://cascadeur.com/help/category/203). Local; the video goes in by drag and drop only. | Treat it as poses only. Its travel, timing and foot plants are weak. For several views or two performers, rebuild outside the editor and import the result onto the rig. |
| Jitter or a wobbling body on raw capture | [Mocap Cleaning](https://cascadeur.com/help/category/203#mocap_cleaning) (2026.3, local) on a selected interval. Keep the strike and the grip out of the interval: it smooths strikes. Use it on capture, not on a take already fitted to the rig: there it re-solved the whole body as capture, moved joints by centimetres at the interval's edges and played with more wobble than it started with. | The reach at contact, the contact frames, and a speed curve against the raw take. |
| Small stop-and-go on a take already fitted to the rig | Tween Machine in Average mode on the rig's points, frame by frame along the span by script, planted feet left out. It is a smoother: it lowers small reversals and does not fix a limb that flips in the solve. | Count the reversals before and after, and play it. Check that letting the rig re-solve added no flip. |
| A planted foot that slides | [Fulcrum Motion Cleaning](https://cascadeur.com/help/category/206) on the planted span only | Where the plant sits now, the step into it, and the foot's height. Over a whole block it re-places plants and lowers the feet. |
| A dense take to edit by hand | [Animation Unbaking](https://cascadeur.com/help/category/221), in spans that end on contact frames | The contact frames: unbaking drifts by centimetres where no key holds. |
| A key pose | [AutoPosing](https://cascadeur.com/help/tools/animation_tools/autoposing). A script places and locks the controllers that matter. | Pin every orientation you care about. Whatever AutoPosing chooses it can choose differently on the next key: feet rolled on edge, a fist turned over, the hips spun. |
| Spacing and timing | Interpolation per interval by script. [Inbetweening](https://cascadeur.com/help/category/278) on long gaps (base layer only). [Easing](https://cascadeur.com/help/category/317) and [Stretching Mode](https://cascadeur.com/help/tools/timeline_tools/track_stretching_mode) at the window. | A speed curve. The keys still on the game's ticks. |
| Weight, follow-through, a body that stops dead | [AutoPhysics](https://cascadeur.com/help/tools/physics_tools/autophysics). Mark plants as fulcrum keys first. Switch it on, then set priority frames, which only take on keys. Set Keep global translation and rotation to 100 on a striking hand over the hit. Answer the Snap dialog "Only keys". | Every contact measured again: plants, grips, reach, the end pose. |
| A hand on a partner or a prop | A constraint from the hand's main point to the target. Bind the main point only; binding the orientation points flips the fist. | The hand against its target on every bound frame. |
| Bodies through the floor or each other | [Collision Penetration Cleaning](https://cascadeur.com/help/category/310). Lower Muscle Stiffness only on what may give. | Grips and plants unchanged; the overlap measured. |
| A local correction to compare on and off | An [Animation Layer](https://cascadeur.com/help/category/318), one per decision, named for it. Whole-layer weight is scriptable. Per-track weights were found only in the window. | Export with the layer on and muted; play both. |
| Two performers | One scene, each character in its own [namespace](https://cascadeur.com/help/getting_started/scenes/scenes_with_multiple_characters). Give the roots distinct names before export. Import animation onto one character's selected joints. Pin the other character when AutoPosing. | Actor identities and order after export. |

On the Indie licence, three of these need more. [Retargeting](https://cascadeur.com/help/category/219) is Pro only. AutoPhysics there solves each character on its own and treats any collider as floor ([plans](https://cascadeur.com/plans)). Retarget outside the editor and import onto the rig, and run physics per character with the partner's contacts pinned.

First runs so far: Mocap Cleaning and Tween Machine, as the table says. Collision Penetration Cleaning, a constraint straight to a partner's joint and per-track layer weights have been read in the vendor's pages and the 2026.3 build but not yet run in this workflow. Record the first run of each beside its take: the call that worked, the settings, and what the checks showed.

Two things to set up before any tool runs. A new 2026.3 scene is 30 fps and resamples a faster take on import, so set the scene's frame rate to the take's first. And a plain trip through the editor's rig is not neutral for a take made elsewhere: the rig's own limb twist moved joints by up to two centimetres. Carry only the editor's change onto the source take (the difference between the scene before and after the tool), and the result plays within hundredths of a millimetre of the edit.

## What stays code

The game decides contact ticks, active ticks and reach. Grips and reaches that answer a live opponent belong to the game too, as does the played comparison through the game's camera. The editor follows them and doesn't own them.

The other code is the layer a model works through:

- **From the scene to numbers.** Every joint's world matrix on every frame. Controllers, locks, fulcrums, keys and interpolation. Layer states. The editor's own collision and fulcrum readouts.
- **From a decision to editor calls.** "This elbow nearer the body over these frames" becomes controller writes, locks, a constraint or a named layer.
- **A receipt for each tool run.** Run the tool on a copy and dump before and after. Record what moved, where, and which contacts and key frames changed.

A person judges a pose by its silhouette in the viewport. A model judges it from those tables against the reference's measures.

## What runs on the vendor's servers

[AI Cloud](https://cascadeur.com/help/category/329) covers Text to Motion, cloud Video Mocap, Mesh and Rigging. Each needs sign-in and subscription credits. Each sends the video, image, mesh, skeleton or keys it works from. Use it only when the project owner has decided to. Every other tool on this page runs on the artist's machine.

## Rehearse an editor upgrade

Use a short neutral clip with two distinguishable actors, an asymmetric gesture and some root travel. A symmetric rest pose can hide a mirror, an actor swap or a lost animation track.

1. Import the original FBX through the game's current importer and preserve the played control. Record the source frame range and rate, the game tick count, actor order, opening places and facing.
2. Open a copy in the candidate editor and export with no artistic edits. The [round-trip probe](roundtrip.py) exercises the editor's FBX scene import and joint export. Use a fresh output directory for each take.
3. Process the exported FBX with the same importer, bind data and settings as the control. Compare both actors at every game tick, including root translation, orientation and elapsed time. The importer's own reconstruction error tells you how well it fits *that file*. Two files can each reconstruct perfectly and still contain different poses. Inspect helpers such as necks and toes separately if the runtime folds them into other joints.
4. Open an existing native scene on a copy, verify the expected actors, and try the smallest edit the new feature should enable. Reopen the saved edit and play its export through the ordinary renderer before choosing a new production default.

Choose the solver explicitly for existing scenes. 2026.3's relaxation doesn't work with older rigs. Keep a baseline with Settings → Equilibrate → Legacy Relaxation, and regenerate the control rig on a second copy to compare the same planted step and hand path. On Linux, check the binary with `cascadeur --help` before debugging a Python hook. The official 2026.3 build requested `GLIBC_2.43` on a Debian 13 host with 2.41. A side-by-side runtime let us test a licensed export without changing the system libraries. [2026.3 release notes](https://cascadeur.com/help/category/327)

Example for a POSIX shell, from the workflow checkout:

```sh
export CASCADEUR_PROBE_SCRIPT="$PWD/docs/animation/roundtrip.py"
export CASCADEUR_PROBE_FBX="/absolute/path/to/neutral-pair.fbx"
export CASCADEUR_PROBE_DIR="/absolute/path/to/a-new-take"
test ! -e "$CASCADEUR_PROBE_DIR" &&
    cascadeur -c 'import os, runpy; runpy.run_path(os.environ["CASCADEUR_PROBE_SCRIPT"])' &&
    test -s "$CASCADEUR_PROBE_DIR/result.json"
```

The directory holds the editor export and a receipt with input and output hashes. Keep it beside the importer report.
