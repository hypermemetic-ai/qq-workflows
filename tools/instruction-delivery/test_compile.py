"""Run with python3 -IB -m unittest discover -s tools/instruction-delivery."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "docs"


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
        for work, review in [("animation", "motion-review"), ("effects", "effects-review")]:
            self.assertEqual(select(bundle, thread="example-other", binding="Visuals", role="review", work_type=work),
                             ["review", "fresh", review])
        self.assertEqual(select(bundle, "disabled", binding="Visuals", work_type="effects"), [])
        self.assertEqual(select(bundle, "example-workflows", binding="Visuals", work_type="effects"), ["implement"])
        for role in ("general", "research", "design", "test"):
            self.assertEqual(len(select(bundle, role=role, work_type="animation")), 1)
        for path in (DOCS / "animation").glob("*.md"):
            self.assertIn(path.read_text(encoding="utf-8").strip(), bundle["documents"]["animation"])

    def test_models_brief(self):
        bundle = self.run_cli(manifest=HERE / "example.json")
        docs = bundle["documents"]
        brief = (DOCS / "modeling/README.md").read_text(encoding="utf-8").strip()
        self.assertEqual(docs["model"], brief)
        guides = re.findall(r"https://github\.com/azakhary/humanoit/blob/([0-9a-f]{40})/(\S+)", brief)
        self.assertEqual(len({revision for revision, path in guides}), 1)
        self.assertLessEqual({
            "AGENTS.md", "skills/humanoit-fitting/SKILL.md", "skills/humanoit-clothing/SKILL.md",
            "skills/humanoit-clothing/references/materials.md", "docs/editor.md", "docs/companion.md",
            "docs/browser-and-mcp.md",
        }, {path for revision, path in guides})
        for term in ("Humanoit", "docs/development/modeling.md", "v13", "private character handoff",
                     "both seats", "60 fps", "blind"):
            self.assertIn(term, brief)

        for phase, role, work, expected in [
            ("planning", "architect", None, ["models", "model"]),
            ("delivery", "architect", None, ["models", "model"]),
            ("delivery", "architect", "model", ["models", "model"]),
            ("delivery", "implementation", "model", ["implement", "model"]),
            ("delivery", "review", "model", ["review", "fresh", "model", "model-review"]),
        ]:
            for route in [dict(thread="example-figure"), dict(thread="example-other", binding="Models")]:
                with self.subTest(phase=phase, role=role, work=work, route=route):
                    ids = select(bundle, phase=phase, role=role, work_type=work, **route)
                    self.assertEqual(ids, expected)
                    body = "\n\n".join(docs[key] for key in ids)
                    self.assertEqual(body.count(brief), 1)
                    self.assertNotRegex(body, r"(?i)blender|zozo|garment tool|try fuller cuts|the first fitting")

    def test_models_boundaries(self):
        bundle = self.run_cli(manifest=HERE / "example.json")
        for role, generic in [("implementation", "implement"), ("review", "review")]:
            for work in (None, "Model", "animation", "effects"):
                self.assertEqual(select(bundle, binding="Models", role=role, work_type=work), [generic])
            self.assertEqual(select(bundle, binding="Models", phase="planning", role=role, work_type="model"),
                             [generic])
            self.assertEqual(select(bundle, thread="example-figure", binding="Visuals", role=role,
                                    work_type="model"), [generic])
            self.assertEqual(select(bundle, "example-workflows", binding="Models", role=role, work_type="model"),
                             [generic])
            self.assertEqual(select(bundle, "disabled", binding="Models", role=role, work_type="model"), [])
        for phase in ("planning", "delivery"):
            self.assertEqual(select(bundle, role="architect", phase=phase, work_type="model"), ["visuals"])
            self.assertEqual(select(bundle, "example-workflows", binding="Models", role="architect", phase=phase), [])
        for role in ("general", "research", "design", "test"):
            self.assertEqual(select(bundle, binding="Models", role=role, work_type="model"),
                             ["delegate" if role == "general" else role])

    def test_game_review_links(self):
        bundle = self.run_cli(manifest=HERE / "example.json")
        review = (DOCS / "modeling/review.md").read_text(encoding="utf-8")
        self.assertIn("docs/modeling/review.md#the-finished-figure", bundle["documents"]["model-review"])
        intro = review.split("## Older character sources", 1)[0]
        self.assertIn("## The finished figure\n", intro)
        self.assertNotRegex(intro, r"(?i)blender|zozo|garment tool|the first fitting|form\.md")
        for heading in ("The inexpensive handoff", "Does the garment change size?", "Visible skin in motion"):
            anchor = heading.lower().rstrip("?").replace(" ", "-")
            self.assertIn("../modeling/review.md#" + anchor, bundle["documents"]["animation"])
            self.assertIn("# " + heading + "\n", review)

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
