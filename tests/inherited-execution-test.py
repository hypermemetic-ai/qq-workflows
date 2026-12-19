"""Offline native Codex v2 fork check. Set CODEX_TEST_BIN to an absolute CLI path."""
import http.server
import itertools
import json
import os
from pathlib import Path
import runpy
import shlex
import sys
import tempfile
import threading
import unittest

fixture = runpy.run_path(str(Path(__file__).with_name("inspect-context-test.py")))
GUARD = Path(__file__).resolve().parents[1] / "tools" / "execution_guard.py"
GUIDE = "Execute the agreed outcome"


class Routing(unittest.TestCase):
    def test_session_controls(self):
        code = runpy.run_path(str(GUARD))
        route = code["route"]
        event = dict(hook_event_name="PreToolUse", session_id="one", tool_name="Bash")
        advisor = code["SCRIPTS"] + "astra_reply.py --advise <<'DRAFT'\nDraft\nDRAFT"
        record = code["LIGHT"] + "-B tools/change_record.py "
        for cmd in (code["ROLE"], code["STATUS"], code["STATUS"] + " --cached",
                    record + "check HEAD", record + "commit -m 'Record this change'"):
            self.assertIsNone(route(dict(event, tool_input=dict(command=cmd)), "one"))
        for cmd in ("ls", "rg task", code["STATUS"] + "; ls", advisor, advisor + "\nls\nDRAFT",
                    record + "commit -m 'x' && echo 'test'", "git diff"):
            check = dict(event, tool_input=dict(command=cmd))
            self.assertEqual(route(check, "one")["permissionDecision"], "deny")
            self.assertIsNone(route(check, "other"))
            self.assertIsNone(route(dict(check, agent_id="child"), "one"))
        start = dict(hook_event_name="SubagentStart", session_id="one", agent_id="child")
        self.assertIsNone(route(start, "other"))
        self.assertIn(GUIDE, route(start, "one")["additionalContext"])
        spawn = dict(event, tool_name="collaborationspawn_agent",
                     tool_input=dict(fork_turns="none", task_name="blind_review"))
        self.assertIsNone(route(spawn, "one"))
        self.assertEqual(route(dict(spawn, agent_id="child"), "one")["permissionDecision"], "deny")


RECORDER = """
import subprocess, sys
from pathlib import Path
event = sys.stdin.buffer.read()
with Path(__file__).with_name('events').open('a') as f:
    print(event.decode().strip(), file=f)
import json
session = json.loads(event)["session_id"]
sys.exit(subprocess.run([sys.executable, '-IB', sys.argv[1], '--session', session], input=event).returncode)
"""


class Script(fixture["Endpoint"]):
    """Only the responses are scripted. Codex does the fork, hooks, shell and steering."""
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        server = self.server
        history = json.dumps(body["input"])
        n = next(server.sequence)
        server.requests.append(history)

        def answer(text):
            return dict(type="message", role="assistant", phase="final_answer",
                        content=[dict(type="output_text", text=text, annotations=[])])

        def call(name, **args):
            if server.code_mode and name == "exec_command":
                return dict(type="custom_tool_call", call_id=f"call_{n}", name="exec",
                            input=f"text(await tools.exec_command({json.dumps(args)}));")
            item = dict(type="function_call", call_id=f"call_{n}", name=name,
                        arguments=json.dumps(args))
            if name in ("spawn_agent", "wait_agent"):
                item["namespace"] = "collaboration"
            return item

        if n == 1:
            item = answer("PRIOR_DECISION")
        elif n == 2:
            item = call("exec_command", cmd="printf PARENT_ATTEMPT", login=False)
        elif n == 3:
            item = call("spawn_agent", fork_turns="none", task_name="maker", message="FRESH_ATTEMPT")
        elif n == 4:
            item = call("spawn_agent", fork_turns="all", task_name="maker", message="MAKE_ONE")
        elif GUIDE in history:
            if "cat private.txt" in history:
                item = answer("FINDING")
            else:
                server.forked.set()
                if not server.corrected.wait(10):
                    self.send_error(408)
                    return
                item = call("exec_command", cmd="cat private.txt", login=False)
        elif "FINDING" in history or n > 10:
            item = answer("PARENT_DECISION")
        else:
            item = call("wait_agent", timeout_ms=10000)

        item.update(id=f"item_{n}", status="completed")
        events = [
            dict(type="response.created", response=dict(id=f"resp_{n}")),
            dict(type="response.output_item.done", output_index=0, item=item),
            dict(type="response.completed", response=dict(id=f"resp_{n}", status="completed", output=[item]))
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in events:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


@unittest.skipUnless(fixture["BIN"], "set CODEX_TEST_BIN to the local Codex CLI")
class Native(unittest.TestCase):
    def test_fork_and_guard(self):
        self.check_fork(False)

    def test_code_mode(self):
        self.check_fork(True)

    def check_fork(self, code_mode):
        tmp = self.enterContext(tempfile.TemporaryDirectory(dir=os.getenv("QQ_JOB_TMP")))
        home = Path(tmp)
        env = dict(PATH=os.environ["PATH"], HOME=tmp, CODEX_HOME=tmp, TMPDIR=tmp)
        provider = self.enterContext(http.server.ThreadingHTTPServer(("127.0.0.1", 0), Script))
        provider.requests = []
        provider.sequence = itertools.count(1)
        provider.code_mode = code_mode
        provider.forked = threading.Event()
        provider.corrected = threading.Event()
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        self.addCleanup(provider.shutdown)

        (home / "private.txt").write_text("PRIVATE_RESULT")
        (home / "record.py").write_text(RECORDER)
        command = shlex.join([sys.executable, "-IB", str(home / "record.py"), str(GUARD)])
        hook = dict(type="command", command=command)
        hooks = home / "hooks.json"
        hooks.write_text(json.dumps(dict(hooks={e: [dict(hooks=[hook])]
                                                for e in ("PreToolUse", "SubagentStart")})))
        config = home / "config.toml"
        config.write_text(f'''model="gpt-6.3-astra"
model_provider="fixture"
model_reasoning_effort="high"
approval_policy="never"
sandbox_mode="read-only"
[features]
multi_agent_v2=true
code_mode={json.dumps(code_mode)}
code_mode_only={json.dumps(code_mode)}
shell_snapshot=false
[model_providers.fixture]
name="fixture"
base_url="http://127.0.0.1:{provider.server_port}/v1"
wire_api="responses"
request_max_retries=0
stream_max_retries=0
''')
        # Trust only these two throwaway hooks, using this binary's hashes.
        with fixture["parent"](env) as host, config.open("a") as f:
            found = host.request("hooks/list", cwds=[tmp])["data"][0]["hooks"]
            self.assertEqual(len(found), 2)
            for h in found:
                self.assertEqual((h["sourcePath"], h["command"]), (str(hooks), command))
                f.write(f'[hooks.state.{json.dumps(h["key"])}]\ntrusted_hash={json.dumps(h["currentHash"])}\n')

        with fixture["parent"](env) as host:
            root = host.request("thread/start", cwd=tmp, historyMode="paginated")["thread"]["id"]
            host.look(root, [dict(type="text", text="ORIGINAL_HOLD")])
            turn = host.request("turn/start", threadId=root,
                                input=[dict(type="text", text="CURRENT_TASK")])["turn"]["id"]
            self.assertTrue(provider.forked.wait(10))
            # Unlike a tool-free inspection, this stream includes real tool activities.
            host.send(dict(id="correction", method="turn/steer", params=dict(
                threadId=root, expectedTurnId=turn, input=[dict(type="text", text="NEW_HOLD")])))
            for line in host.process.stdout:
                event = json.loads(line)
                if event.get("id") == "correction":
                    self.assertEqual(event["result"]["turnId"], turn)
                    provider.corrected.set()
                if event.get("method") == "turn/completed" and event["params"]["threadId"] == root:
                    self.assertEqual(event["params"]["turn"]["status"], "completed")
                    break
            else:
                self.fail("Parent turn did not finish")

        events = [json.loads(line) for line in (home / "events").read_text().splitlines()]
        parent, child = [e for e in events if e.get("tool_name") == "Bash"]
        start, = [e for e in events if e["hook_event_name"] == "SubagentStart"]
        calls = [e["tool_input"]["fork_turns"] for e in events
                 if e.get("tool_name") == "collaborationspawn_agent"]
        self.assertEqual(calls, ["none", "all"])
        self.assertEqual(parent["session_id"], child["session_id"])
        self.assertNotIn("agent_id", parent)
        self.assertEqual(child["agent_id"], start["agent_id"])
        self.assertTrue(provider.corrected.is_set())
        before, after = [x for x in provider.requests if GUIDE in x]
        for token in ("ORIGINAL_HOLD", "PRIOR_DECISION", "CURRENT_TASK",
                      "Command blocked by PreToolUse hook", "Tool call blocked by PreToolUse hook", "MAKE_ONE"):
            self.assertIn(token, before)
        self.assertIn("PRIVATE_RESULT", after)
        self.assertNotIn("NEW_HOLD", after)
        for history in provider.requests:
            if GUIDE not in history:
                self.assertNotIn("PRIVATE_RESULT", history)
                self.assertNotIn("cat private.txt", history)
        for token in ("NEW_HOLD", "FINAL_ANSWER", "FINDING"):
            self.assertIn(token, provider.requests[-1])


if __name__ == "__main__":
    unittest.main()
