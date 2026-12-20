"""Run with python3 -IB -m unittest discover -s tools/instruction-delivery."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent


def select(bundle, project="example-3sen", *, thread=None, binding=None, phase="delivery",
           role="implementation", work_type=None):
    """Independent check of the host's selection contract against compiled bytes."""
    if project not in bundle["projects"]:
        return []
    config = bundle["projects"][project]
    domain = binding or config.get("threads", {}).get(thread, config.get("domain", "General"))
    context = dict(project=project, domain=domain, phase=phase, role=role, workType=work_type)
    return list(dict.fromkeys(doc for rule in bundle["rules"]
                              if all(context[k] == v for k, v in rule.items() if k != "documents")
                              for doc in rule["documents"]))


class Compiler(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ.get("QQ_JOB_TMP"))
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.manifest = self.root / "private.json"
        self.output = self.root / "workflow-support" / "instructions.json"
        (self.root / "a").write_bytes("Private Ω\r\n".encode())
        (self.root / "b").write_bytes(b"\xef\xbb\xbfB")
        self.data = dict(version=1, projects={"demo": {}}, documents={"guide": ["a", str(self.root / "b")]},
                         rules=[{"documents": ["guide"]}])

    def run_cli(self, ok=True, manifest=None):
        if not manifest:
            self.manifest.write_text(json.dumps(self.data), encoding="utf-8")
            manifest = self.manifest
        result = subprocess.run([sys.executable, "-IB", HERE / "compile.py", manifest, self.output],
                                cwd=self.root.parent, capture_output=True)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertNotIn(b"Private", result.stderr)
        self.assertNotIn(str(self.root).encode(), result.stderr)
        if ok:
            self.assertEqual(result.stderr, b"")
            return json.loads(self.output.read_text(encoding="utf-8"))

    def test_sources_and_private_replacement(self):
        value = self.run_cli()
        self.assertEqual(value, {**self.data, "documents": {"guide": "Private Ω\n\nB"}})
        self.assertIn("Ω".encode(), self.output.read_bytes())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.output.parent.stat().st_mode), 0o700)
            self.output.chmod(0o644)
            with self.output.open("rb") as previous:
                (self.root / "a").write_bytes(b"New")
                self.run_cli()
                self.assertIn(b"Private", previous.read())
            self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
            self.assertNotIn(b"Private", self.output.read_bytes())

    def test_failures_keep_last_version(self):
        self.run_cli()
        original = self.output.read_bytes()
        (self.root / "bad").write_bytes(b"\xff")
        (self.root / "blank").write_bytes(b" ")
        base = self.data
        cases = [dict(version=v) for v in [True, 1.0, 2]]
        cases += [dict(Private="value"), dict(projects=[]), dict(projects={"id": {"threads": {"x": 1}}}),
                  dict(projects={"id": {"unknown": 1}}), dict(documents=[]), dict(rules={})]
        cases += [dict(documents={"guide": v}) for v in ["a", [], [False], ["bad"], ["blank"], ["Private"], ["."]]]
        cases += [dict(rules=[{"documents": ["guide"], **v}]) for v in [
            dict(phase="unknown"), dict(role="typo"), dict(workType=None), dict(domain=" "),
            dict(worktype="wrong"), dict(documents=["Private"]), dict(documents=[])]]
        for change in cases:
            with self.subTest(change=change):
                self.data = {**base, **change}
                self.run_cli(False)
                self.assertEqual(self.output.read_bytes(), original)
        for raw in [b"{", b'{"Private":1,"Private":2}', b"\xff"]:
            self.manifest.write_bytes(raw)
            self.run_cli(False, self.manifest)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])
        self.assertEqual(self.output.read_bytes(), original)

    def test_input_is_never_replaced(self):
        self.output = self.root / "a"
        self.run_cli(False)
        self.assertEqual(self.output.read_bytes(), "Private Ω\r\n".encode())
        self.output = self.manifest
        self.run_cli(False)
        self.assertEqual(json.loads(self.manifest.read_text()), self.data)

    def test_example(self):
        bundle = self.run_cli(manifest=HERE / "example.json")
        self.assertEqual(select(bundle, work_type="animation"), ["implement", "animation"])
        self.assertEqual(select(bundle, work_type="effects"), ["implement", "effects"])
        self.assertEqual(select(bundle, work_type="Animation"), ["implement"])
        self.assertEqual(select(bundle), ["implement"])
        self.assertEqual(select(bundle, role="architect", phase="planning", work_type="animation"), ["visuals"])
        self.assertEqual(select(bundle, phase="planning", work_type="animation"), ["implement"])
        self.assertEqual(select(bundle, thread="example-figure", role="architect"), ["models"])
        self.assertEqual(select(bundle, thread="example-figure", work_type="model"), ["implement", "model"])
        for work, domain, review in [("animation", "Visuals", "motion-review"),
                                     ("effects", "Visuals", "effects-review"), ("model", "Models", "model-review")]:
            self.assertEqual(select(bundle, thread="example-other", binding=domain, role="review", work_type=work),
                             ["review", "fresh", review])
        self.assertEqual(select(bundle, "disabled", binding="Visuals", work_type="effects"), [])
        self.assertEqual(select(bundle, "example-workflows", binding="Visuals", work_type="effects"), ["implement"])
        for role in ("general", "research", "design", "test"):
            self.assertEqual(len(select(bundle, role=role, work_type="animation")), 1)
        for folder, key in [("animation", "animation"), ("modeling", "model")]:
            for path in (HERE.parents[1] / "docs" / folder).glob("*.md"):
                self.assertIn(path.read_text(encoding="utf-8").strip(), bundle["documents"][key])

    def test_order_and_restore(self):
        self.data["documents"]["more"] = ["b"]
        self.data["rules"] += [{"domain": "General", "documents": ["more", "guide", "more"]}]
        bundle = self.run_cli()
        self.assertEqual(select(bundle, "demo"), ["guide", "more"])
        self.assertEqual(select(bundle, "demo", binding="Other"), ["guide"])
        restored = json.loads(self.output.read_bytes())
        self.assertEqual(select(restored, "demo"), ["guide", "more"])


if __name__ == "__main__":
    unittest.main()
