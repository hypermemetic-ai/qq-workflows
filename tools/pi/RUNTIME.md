# Pi on infer1

Run `tools/pi/install.sh` from the trusted checkout. It installs the locked
[Pi](https://pi.dev/) package and dependencies with lifecycle scripts disabled
in `~/.local/share/qq-workflows/pi/runtime/1.10.0`. The installer checks the
lockfile and CLI version on reuse. A version change needs a new directory,
lockfile, launcher path and compatibility check. Leave any in-use version alone.

## Identity

The [native Pi subscription flow](https://docs.pi.dev/latest/subscriptions)
for this profile is **openai-codex**. It uses a separate sign-in. Never point
Pi at a Codex credential file. The account router for Codex app-server does
not select or refresh this login. No app-server proxy is required.

For a first sign-in from an interactive terminal, use the private profile and
choose the headless device option when needed. Keep the code and callback private.

```sh
umask 077
base="$HOME/.local/share/qq-workflows/pi"
mkdir -p "$base/agent"
cd "$base"
PI_CODING_AGENT_DIR="$base/agent" PI_OFFLINE=1 \
  "$base/runtime/1.10.0/node_modules/.bin/pi" auth login openai-codex
```

From the Workflows checkout check readiness without refreshing credentials.

```sh
tools/pi/pi-architect auth check --provider openai-codex --json --no-refresh
```

Pi ships `openai-codex/gpt-6.3-astra` with high and xhigh thinking.
`QQ_PI_EFFORT` sets the starting value. T3 may select effort over RPC.
`QQ_PI_PRIORITY=1` requests Fast via the two provider payload hooks. Pi's
standard model metadata omits service tiers and its simple stream ignores
the raw API's serviceTier option. A catalog match and offline request tests
do not establish account access, effective priority, or sustained operation.

## Launch boundary

[pi-architect](pi-architect) is the T3 binary for the named Workflows
instance. It handles discovery separately, disables automatic network
updates, pins the private agent directory, and discards inherited Pi and
OpenAI settings. Offline mode still allows inference. T3 supplies its
own permission extension. Model calls begin with built-ins disabled.
The [execution profile](EXECUTION.md) selects tools by role.

The launcher checks the T3 thread, project, selected instance and model,
runtime mode, worktree and Git common directory. The T3 Pi bridge supplies
no project ID. Read-only queries check thread and task routing against
T3's current projection. A schema change that breaks the check stops
launch. Recheck invocation patterns and the projection on T3 upgrades.

Full-access leads get the [background controls](background.ts) and
[Git tools](controls.ts). This Pi profile replaces routine advisor consultation
with an explicit `report_issue` fork. Other profiles and shared instructions
are unchanged. Only a verified, single-use
[handoff](handoff.ts) enables the execution tool set in a full-access Pi
child. Unrelated delegated checks and restricted sessions can only
request inspection of [the execution guide](../../docs/execution.md) and
[the Pi profile](PROFILE.md). These checks narrow tool access within Pi.
They provide no operating-system isolation. Trust only the specified
checkout and extension sources. Pi loads the project instructions, then the
launcher appends the shared owner guidance and the Pi profile.
