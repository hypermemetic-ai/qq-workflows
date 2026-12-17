"""Offline checks. Set CODEX_TEST_BIN to also inspect native requests to a local fixture."""
from base64 import b64decode
from contextlib import contextmanager
import http.server
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import inspect_context as c


def message(phase, text="finding"):
    return dict(method="item/completed", params=dict(threadId="view", turnId="t",
                item=dict(type="agentMessage", phase=phase, text=text)))


def read(events):
    process = SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO(
        "".join(json.dumps(e) + "\n" for e in events)))
    return c.Server(process).look("view", [])


class Protocol(unittest.TestCase):
    def test_final_only(self):
        ack = dict(id=1, result=dict(turn=dict(id="t")))
        done = dict(method="turn/completed", params=dict(threadId="view",
                    turn=dict(id="t", status="completed")))
        final = message("final_answer")
        self.assertEqual(read([ack, message("commentary"), final, done]), "finding")
        for event in (message("partial_answer"), message(None), message("commentary"),
                      message("final_answer", "x"*4097), message("final_answer", "  ")):
            with self.assertRaises(RuntimeError):
                read([ack, event, done])
        for events in [[ack, final], [ack, final, dict(method="turn/completed",
                       params=dict(threadId="view", turn=dict(id="t", status="failed")))]]:
            with self.assertRaises(RuntimeError):
                read(events)
        for event in (dict(method="model/rerouted"), dict(method="thread/compacted"),
                      dict(id=31, method="approval"),
                      *(dict(method="item/"+phase, params=dict(item=dict(type="commandExecution")))
                        for phase in ("started", "completed"))):
            for pos in (0, 1, 2):
                events = [ack, final, done]
                events.insert(pos, event)
                with self.assertRaises(RuntimeError):
                    read(events)

    def test_inputs_and_parent(self):
        with tempfile.TemporaryDirectory(dir=os.getenv("QQ_JOB_TMP")) as tmp:
            path = Path(tmp) / "photo.jpg"
            for fault in ("none", "changed", "corrected", "early", "effort", "different",
                          "persistent", "network", "legacy"):
                with self.subTest(fault=fault):
                    path.write_bytes(b"original")
                    calls = []

                    def request(method, **params):
                        calls.append(method)
                        if method == "config/read":
                            return dict(config=dict(mcp_servers={"a.b": {}}))
                        self.assertEqual(params["threadId"], "parent")
                        if method == "thread/read":
                            return dict(thread=dict(id="parent", cwd=tmp, ephemeral=False,
                                historyMode="legacy" if fault=="legacy" else "paginated",
                                reasoningEffort=None if fault=="effort" else "high",
                                model="m", modelProvider="provider"))
                        if method == "thread/turns/list":
                            return dict(data=[dict(id="turn")])
                        if method == "thread/items/list":
                            self.assertEqual(params["turnId"], "turn")
                            count = calls.count(method)
                            changed = (fault=="corrected" and count==3) or (fault=="early" and count==2)
                            return dict(data=[dict(turnId="turn", item=dict(type="userMessage",
                                                   id="new" if changed else "old"))])
                        self.assertEqual(method, "thread/fork")
                        self.assertTrue(params["ephemeral"])
                        self.assertFalse(params["config"]["mcp_servers"]["a.b"]["enabled"])
                        return dict(thread=dict(id="view", ephemeral=fault!="persistent",
                                    forkedFromId="parent"), model="x" if fault=="different" else "m",
                                    modelProvider="provider", sandbox=dict(type="readOnly",
                                    networkAccess=fault=="network"), approvalPolicy="never")

                    def look(thread, inputs, **params):
                        self.assertIn(fault, ("none", "changed", "corrected"))
                        self.assertEqual((thread, params["effort"]), ("view", "high"))
                        path.write_bytes(b"substitute")
                        self.assertEqual(b64decode(inputs[1]["url"].split(",")[1]), b"original")
                        if fault != "changed":
                            path.write_bytes(b"original")
                        return "finding"

                    server = SimpleNamespace(request=request, look=look)
                    if fault == "none":
                        self.assertEqual(c.inspect(server, "parent", "why?", [path]), "finding")
                    else:
                        with self.assertRaises(RuntimeError):
                            c.inspect(server, "parent", "why?", [path])


class Endpoint(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(body)
        n = len(self.server.requests)
        text = f"answer_{n}"
        item = dict(type="message", id=f"msg_{n}", role="assistant", phase="final_answer",
                    status="completed", content=[dict(type="output_text", text=text, annotations=[])])
        events = [
            dict(type="response.created", response=dict(id=f"resp_{n}")),
            dict(type="response.output_item.added", output_index=0,
                 item=dict(item, content=[], status="in_progress")),
            dict(type="response.output_text.delta", item_id=item["id"], output_index=0,
                 content_index=0, delta=text),
            dict(type="response.output_item.done", output_index=0, item=item),
            dict(type="response.completed", response=dict(id=f"resp_{n}", status="completed", output=[item]))
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in events:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


BIN = os.getenv("CODEX_TEST_BIN")


@contextmanager
def parent(env):
    with subprocess.Popen([BIN, "app-server", "--stdio"], cwd=env["HOME"], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as child:
        timer = threading.Timer(45, child.kill)
        timer.start()
        try:
            server = c.Server(child)
            server.request("initialize", clientInfo=dict(name="test", version="1"),
                           capabilities=dict(experimentalApi=True))
            server.send(dict(method="initialized"))
            yield server
        finally:
            timer.cancel()
            child.terminate()


@unittest.skipUnless(BIN, "set CODEX_TEST_BIN to the local Codex CLI")
class Native(unittest.TestCase):
    def test_input_and_restart(self):
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as provider:
            provider.requests = []
            threading.Thread(target=provider.serve_forever, daemon=True).start()
            self.addCleanup(provider.shutdown)
            with tempfile.TemporaryDirectory(dir=os.getenv("QQ_JOB_TMP")) as tmp:
                home = Path(tmp)
                env = dict(PATH=os.environ["PATH"], HOME=tmp, CODEX_HOME=tmp, TMPDIR=tmp)
                config = home / "config.toml"
                config.write_text(f'''model="gpt-6.3-astra"
model_reasoning_effort="high"
model_provider="fixture"
[model_providers.fixture]
name="fixture"
base_url="http://127.0.0.1:{provider.server_port}/v1"
wire_api="responses"
request_max_retries=0
stream_max_retries=0
''')
                image = home / "dot.png"
                image.write_bytes(b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
                                            "AAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="))
                sample = home / "note.txt"
                sample.write_text("scratch_only")
                with parent(env) as host:
                    thread = host.request("thread/start", cwd=tmp, historyMode="paginated")["thread"]["id"]
                    host.look(thread, [dict(type="text", text="Keep the original hold")])
                    with config.open("a") as f:
                        f.write("""[mcp_servers.'test.dot']
command="sh"
args=["-c","touch invoked"]
""")
                    result = subprocess.run([sys.executable, "-IB", c.__file__, "--codex", BIN,
                                             "inspect_only", sample, image], cwd=tmp,
                                            env=dict(env, CODEX_THREAD_ID=thread),
                                            text=True, capture_output=True, timeout=25)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), "answer_2")
                    self.assertFalse((home / "invoked").exists())
                    config.write_text(config.read_text().split("[mcp_servers")[0])
                    host.look(thread, [dict(type="text", text="Retain " + result.stdout)])
                with parent(env) as host:
                    host.request("thread/resume", threadId=thread, excludeTurns=True)
                    host.look(thread, [dict(type="text", text="Continue")])
                self.assertEqual(len(provider.requests), 4)
                for i, request in enumerate(provider.requests):
                    inputs = json.dumps(request["input"])
                    self.assertIn("Keep the original hold", inputs)
                    self.assertEqual("answer_1" in inputs, i > 0)
                    for key in ("scratch_only", "inspect_only", "input_image"):
                        self.assertEqual(key in inputs, i == 1, (i, key))
                    self.assertEqual("answer_2" in inputs, i > 1)
                observation = provider.requests[1]
                self.assertEqual(observation["reasoning"]["effort"], "high")
                for tool in observation["tools"]:
                    self.assertEqual(tool.get("name"), "message_user")
                    for inner in tool["tools"]:
                        self.assertEqual(inner["name"], "request_user_input")


if __name__ == "__main__":
    unittest.main()
