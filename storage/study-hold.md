# Keeping an idle study available

Use a hold on infer1 when a reader needs a live path under `~/tmp/studies` to stay on the original volume. An archive link can change how sibling paths resolve or which machine can open a file. Let ordinary completed studies move. Put lasting inputs in maintained project storage when practical.

Give the tool the paths the reader actually opens. Include files constructed by scripts. A directory protects its study, but does not trace every file in it. For example, a player and its court can come through different chains.

```sh
cd ~/tmp/studies/current-fit
qq-study-hold plan ./player ./court/day.bin
qq-study-hold add --owner 'Models, standing comparison' --until 'replacement player and court verified' ./player ./court/day.bin
```

Use the returned ID in the handoff. Run `qq-study-hold check ID` after changing inputs or resuming work, and test access from the intended machine. If the reader changes paths, hold the replacement and verify it before releasing the old one. Each consumer gets its own ID. Review `qq-study-hold list` when looking for space. Once the consumer is finished, `qq-study-hold release ID` removes only that hold’s matching notes. No automatic expiry.

`plan` traces links and parent steps without changing anything. `add` repeats the trace under the archive lock. A busy lock means retry after the move. Missing locks, interrupted moves, changed notes and already archived roots need investigation. Leave unfamiliar markers alone. The hold protects placement. It cannot prevent content edits or deletion, verify a build, or make an unavailable mount accessible.

## Why this works

The current survey ignores reads on the noatime home volume. An old `.keep` is eligible. The tool pairs one small file in each study with a hard link under the hidden sibling `.study-holds`. The nightly selector omits cross-study groups. The supported archive wrappers and this tool use the same lock, and the mover checks for hard links outside the selected set. Retest both selection and the mover if that contract changes.

For disposable `/scratch` inputs keep the directory locked with `flock` throughout use, including gaps between stages. Keep any sole copy needed across jobs elsewhere. The archive hold does not apply to scratch.
