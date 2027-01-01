"""Integration tests: synthetic toolchain faults plus real pinned Blood drift."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "docgate.py"
REAL_29 = os.environ.get("DOCGATE_MATRIX_29")
REAL_30 = os.environ.get("DOCGATE_MATRIX_30")


class MatrixCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="docgate-matrix-qa-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def doc(self, tag="blood,no_run", body="namespace x\nfn f() -> u64 { 1 }"):
        return self.write("docs.md", f"```{tag}\n{body}\n```\n")

    def fake(self, version, *, name=None, scenario="pass", banner=None, mutation=None):
        """Local synthetic executable only; never runs the snippet."""
        script = f"""#!{sys.executable}
import json
from pathlib import Path
import sys
VERSION = {version!r}
SCENARIO = {scenario!r}
MUTATION = {mutation!r}
BANNER = {banner!r}
if sys.argv[1:] == ['--version']:
    print(BANNER if BANNER is not None else 'blood ' + VERSION + ' (synthetic test only)')
    sys.exit(0)
if sys.argv[-4:-1] != ['--json', 'check', '--offline']:
    print('unexpected invocation', file=sys.stderr)
    sys.exit(2)
source = Path(sys.argv[-1]).read_text()
if MUTATION:
    for path, content in MUTATION:
        Path(path).write_text(content)
if SCENARIO == 'snapshot':
    assert 'original' in source and 'edited' not in source
    assert 'original' in Path('src/context/api.blood').read_text()
if SCENARIO == 'replace':
    with Path(__file__).open('a') as stream:
        stream.write('\\n# changed during test\\n')
if SCENARIO == 'invalid-json':
    print('not a report')
    sys.exit(0)
if SCENARIO == 'workspace-refusal':
    print(json.dumps({{'route':'query-v2','ok':False,'error':'workspace_refused','message':'no workspace'}}))
    sys.exit(1)
if SCENARIO == 'contradict':
    print(json.dumps({{'route':'query-v2','ok':True,'diagnostics':[]}}))
    sys.exit(1)
if SCENARIO == 'contradict-zero':
    print(json.dumps({{'route':'query-v2','ok':False,'diagnostics':['x']}}))
    sys.exit(0)
if SCENARIO == 'reject':
    print(json.dumps({{'route':'query-v2','ok':False,'diagnostics':['synthetic check rejection at src/snippet.blood:2:1']}}))
    sys.exit(1)
print(json.dumps({{'route':'query-v2','ok':True,'diagnostics':[]}}))
sys.exit(0)
"""
        path = self.write(name or ("compiler-" + version), script)
        path.chmod(0o700)
        return path

    def pair(self, first=None, second=None):
        a = first or self.fake("0.0.29")
        b = second or self.fake("0.0.30")
        return ("--matrix", f"0.0.29={a}", "--matrix", f"0.0.30={b}")

    def invoke(self, *args, expected=0, machine=True):
        cmd = [sys.executable, str(CLI)]
        if machine:
            cmd += ["--json"]
        proc = subprocess.run(cmd + list(map(str, args)), cwd=self.root,
                              text=True, capture_output=True, timeout=180)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        if not machine:
            return proc.stdout
        report = json.loads(proc.stdout)
        self.assertEqual(report["schema"], "blood-docgate/matrix-v1")
        self.assertEqual(report["exit_code"], expected)
        self.assertEqual(sum(report["counts"].values()), len(report["results"]))
        return report


class SyntheticMatrix(MatrixCase):
    def test_explicit_matrix_and_human_output(self):
        pair = self.pair()
        path = self.doc("blood,run", "namespace x\npub fn main() -> u8 { 7u8 }")
        report = self.invoke(*pair, path)
        self.assertEqual(report["counts"]["compatible"], 1)
        self.assertEqual(report["snapshot"]["document_count"], 1)
        self.assertTrue(report["comparison_complete"])
        self.assertEqual([c["status"] for c in report["results"][0]["checks"]], ["checked", "checked"])
        self.assertTrue(all(len(t["executable_sha256"]) == 64 for t in report["toolchains"]))
        output = self.invoke(*pair, path, machine=False)
        self.assertIn("COMPATIBLE", output)
        self.assertIn("0.0.29 checked | 0.0.30 checked", output)
        self.assertIn("check-only", output)

    def test_synthetic_drift_never_passes_with_allow_empty(self):
        first = self.fake("0.0.29")
        second = self.fake("0.0.30", scenario="reject")
        report = self.invoke(*self.pair(first, second), "--allow-empty", self.doc(), expected=1)
        self.assertEqual(report["counts"]["drift"], 1)
        self.assertEqual(report["results"][0]["checks"][1]["status"], "failed")
        self.assertIn("docs.md:3:", report["results"][0]["checks"][1]["detail"])

    def test_deferred_gate_is_explicit(self):
        path = self.write("mixed.md", "```blood\nnamespace x\nfn f() {}\n```\n"
                          "```blood,test\nnamespace x\ntest \"ok\" { assert true }\n```\n")
        pair = self.pair()
        report = self.invoke(*pair, path, expected=1)
        self.assertEqual(report["counts"]["compatible"], 1)
        self.assertEqual(report["counts"]["deferred"], 1)
        self.assertTrue(report["comparison_complete"])
        self.invoke(*pair, "--allow-deferred", path)

    def test_empty_and_no_verified_examples(self):
        pair = self.pair()
        path = self.doc("blood,ignore", "illustrative")
        report = self.invoke(*pair, path, expected=1)
        self.assertTrue(report["no_verified_examples"])
        self.invoke(*pair, "--allow-empty", path)
        path = self.doc("blood,test", "namespace x\ntest \"ok\" { assert true }")
        self.invoke(*pair, "--allow-empty", path, expected=1)
        self.invoke(*pair, "--allow-deferred", path, expected=1)
        self.invoke(*pair, "--allow-deferred", "--allow-empty", path)

    def test_malformed_fence_fails_even_with_allow_empty(self):
        pair = self.pair()
        path = self.write("bad.md", "```blood,typo\nsource\n```\n")
        report = self.invoke(*pair, "--allow-empty", path, expected=1)
        self.assertEqual(report["counts"]["fence_failed"], 1)
        self.assertEqual(report["results"][0]["checks"], [])

    def test_invalid_pairs_fail_closed(self):
        path = self.doc()
        fake = self.fake("0.0.29")
        for pairs in (
            ("--matrix", f"0.0.29={fake}"),
            ("--matrix", "7.7.7=/missing", "--matrix", "0.0.30=/missing"),
            ("--matrix", "0.0.29=blood", "--matrix", "0.0.30=/missing"),
            ("--matrix", "0.0.29=/missing", "--matrix", "0.0.30=/missing"),
        ):
            with self.subTest(pairs=pairs):
                report = self.invoke(*pairs, path, expected=2)
                self.assertFalse(report["comparison_complete"])
                self.assertTrue(report["tool_errors"])
                self.assertEqual(report["results"], [])

    def test_duplicate_versions_and_file_identities(self):
        a = self.fake("0.0.29")
        b = self.fake("0.0.30")
        path = self.doc()
        report = self.invoke("--matrix", f"0.0.29={a}", "--matrix", f"0.0.29={b}", path, expected=2)
        self.assertIn("duplicate matrix version", report["tool_errors"][0])
        alias = self.root / "alias"
        alias.symlink_to(a)
        report = self.invoke(*self.pair(a, alias), path, expected=2)
        self.assertIn("same file", report["tool_errors"][0])
        copy = self.root / "copy"
        copy.write_bytes(a.read_bytes())
        copy.chmod(0o700)
        report = self.invoke(*self.pair(a, copy), path, expected=2)
        self.assertIn("duplicate matrix executable content", report["tool_errors"][0])

    def test_wrong_or_ambiguous_version_banner(self):
        a = self.fake("0.0.29")
        b = self.fake("0.0.30", banner="blood 0.0.29 (wrong version)")
        report = self.invoke(*self.pair(a, b), self.doc(), expected=2)
        self.assertIn("different or invalid version", report["tool_errors"][0])
        b = self.fake("0.0.30", banner="blood 0.0.30\nblood 0.0.29")
        self.invoke(*self.pair(a, b), self.doc(), expected=2)

    def test_infrastructure_not_drift(self):
        a = self.fake("0.0.29")
        for scenario in ("invalid-json", "workspace-refusal", "contradict", "contradict-zero"):
            with self.subTest(scenario=scenario):
                b = self.fake("0.0.30", scenario=scenario)
                report = self.invoke(*self.pair(a, b), self.doc(), expected=2)
                self.assertEqual(report["counts"]["drift"], 0)
                self.assertEqual(report["counts"]["error"], 1)
                self.assertFalse(report["comparison_complete"])

    def test_same_snapshot_even_after_concurrent_edit(self):
        path = self.doc(body="namespace x\nfn original() -> u64 { 1 }")
        ctx = self.write("source/api.blood", "namespace api\nfn original() -> u64 { 1 }\n")
        raw_doc, raw_context = path.read_bytes(), ctx.read_bytes()
        a = self.fake("0.0.29", scenario="snapshot", mutation=[
            (str(path), "```blood\nnamespace edited\n```\n"),
            (str(ctx), "namespace edited\n"),
        ])
        b = self.fake("0.0.30", scenario="snapshot")
        report = self.invoke(*self.pair(a, b), "--context", ctx.parent, path)
        self.assertEqual(report["counts"]["compatible"], 1)
        self.assertNotEqual(path.read_bytes(), raw_doc)
        self.assertNotEqual(ctx.read_bytes(), raw_context)
        manifest = {"documents": [{"path": "docs.md", "sha256": hashlib.sha256(raw_doc).hexdigest()}],
                    "context": [{"path": "api.blood", "sha256": hashlib.sha256(raw_context).hexdigest()}]}
        digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=True,
                                          separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(report["snapshot"]["sha256"], digest)
        self.assertEqual(report["snapshot"]["context_files"], 1)

    def test_changed_executable_invalidates_observations(self):
        a = self.fake("0.0.29")
        b = self.fake("0.0.30", scenario="replace")
        report = self.invoke(*self.pair(a, b), self.doc(), expected=2)
        self.assertFalse(report["comparison_complete"])
        self.assertIn("changed during checks", report["tool_errors"][0])
        self.assertEqual(report["counts"]["compatible"], 0)
        self.assertEqual(report["counts"]["error"], 1)

    def test_conflicting_execution_options_rejected(self):
        pair = self.pair()
        for opts in (("--run-trusted",), ("--list",), ("--compiler", "blood")):
            proc = subprocess.run([sys.executable, str(CLI), *pair, *opts, str(self.doc())],
                                  cwd=self.root, text=True, capture_output=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("cannot be combined", proc.stderr)


@unittest.skipUnless(REAL_29 and REAL_30, "set DOCGATE_MATRIX_29 and DOCGATE_MATRIX_30 for real compiler integration")
class RealMatrix(MatrixCase):
    def real_pair(self):
        return self.pair(REAL_29, REAL_30)

    def test_real_original_examples_and_deferred(self):
        report = self.invoke(*self.real_pair(), "--allow-deferred",
                             ROOT / "examples/quickstart.md", ROOT / "examples/comments.blood")
        self.assertEqual(report["counts"]["compatible"], 3)
        self.assertEqual(report["counts"]["deferred"], 1)
        self.assertEqual(report["counts"]["ignored"], 1)
        self.assertTrue(report["comparison_complete"])

    def test_real_version_specific_ownership_drift(self):
        report = self.invoke(*self.real_pair(), ROOT / "tests/fixtures/ownership-drift.md", expected=1)
        self.assertEqual(report["counts"]["drift"], 2)
        self.assertEqual(report["counts"]["compatible"], 1)
        self.assertEqual(report["counts"]["rejected"], 1)
        self.assertTrue(report["comparison_complete"])
        drifts = [r for r in report["results"] if r["status"] == "drift"]
        self.assertEqual([[c["status"] for c in r["checks"]] for r in drifts],
                         [["checked", "failed"], ["checked", "failed"]])
        self.assertIn("live_view", drifts[0]["checks"][1]["detail"])
        self.assertIn("view_escapes", drifts[1]["checks"][1]["detail"])

    def test_real_context_both_versions(self):
        report = self.invoke(*self.real_pair(), "--context", ROOT / "examples/context",
                             ROOT / "examples/context-demo.md")
        self.assertEqual(report["counts"]["compatible"], 1)
        self.assertEqual(report["snapshot"]["context_files"], 1)


if __name__ == "__main__":
    unittest.main()
