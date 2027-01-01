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
CORE = ROOT / "build" / "docgate-core"
COMPILER = os.environ.get("BLOOD_BIN", "blood")


class DocGate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="docgate-qa-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixture(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
        return path

    def invoke(self, *args, compiler=COMPILER, expected=0):
        cmd = [sys.executable, str(CLI), "--compiler", compiler, "--json", *map(str, args)]
        proc = subprocess.run(cmd, cwd=self.root, text=True, capture_output=True, timeout=180)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["schema"], "blood-docgate/v1")
        self.assertEqual(report["exit_code"], expected)
        self.assertEqual(sum(report["counts"].values()), len(report["results"]))
        return report

    def test_list_never_invokes_compiler(self):
        r = self.invoke("--list", ROOT / "examples/quickstart.md", ROOT / "examples/comments.blood",
                        compiler="/does-not-exist")
        self.assertIsNone(r["compiler"])
        self.assertEqual(r["counts"]["planned"], 4)
        self.assertEqual(r["counts"]["ignored"], 1)
        self.assertEqual([x["line"] for x in r["results"]], [4, 5, 12, 21, 28])

    def test_fence_nesting_and_tilde_and_indent(self):
        path = self.fixture("fences.md",
            "````markdown\n```blood\nnot an example\n```\n````\n"
            "  ~~~~blood,no_run\n  namespace x\n  fn f()->u64 { 1 }\n  ~~~~\n"
            "````blood\n```\n````\n")
        r = self.invoke("--list", path)
        self.assertEqual([(x["line"], x["end_line"], x["mode"]) for x in r["results"]],
                         [(6, 9, "no_run"), (10, 12, "check")])

    def test_invalid_tag_fails(self):
        path = self.fixture("invalid.md", "```blood,typo\nfn f() {}\n```\n")
        r = self.invoke("--list", path, expected=1)
        self.assertEqual(r["results"][0]["detail"], "unknown-tag")

    def test_unclosed_fails(self):
        path = self.fixture("open.md", "heading\n~~~blood\nnamespace x\n")
        r = self.invoke("--list", path, expected=1)
        self.assertEqual(r["results"][0]["line"], 2)
        self.assertEqual(r["results"][0]["detail"], "unclosed-blood-fence")

    def test_doc_comments_cannot_bridge_source(self):
        path = self.fixture("broken.blood", "/// ```blood\n/// namespace x\nfn actual() {}\n/// ```\n")
        r = self.invoke("--list", path, expected=1)
        self.assertEqual(r["results"][0]["line"], 1)
        self.assertEqual(r["results"][0]["detail"], "unclosed-blood-fence")

    def test_empty_and_ignore_only(self):
        p = self.fixture("empty.md", "```blood,ignore\ninvalid\n```\n")
        self.invoke("--list", p, expected=1)
        allowed = self.invoke("--list", "--allow-empty", p)
        self.assertTrue(allowed["no_verified_examples"])
        q = self.fixture("none.md", "# No code")
        self.invoke("--list", q, expected=1)

    def test_bad_utf8_and_oversize(self):
        p = self.fixture("invalid.md", b"\xff")
        self.invoke("--list", p, expected=2)
        q = self.fixture("huge.md", b"x" * (512 * 1024 + 1))
        self.invoke("--list", q, expected=2)

    def test_symlink_scope_and_hidden_skip(self):
        self.fixture("docs/visible.md", "```blood\nnamespace visible\n```\n")
        self.fixture("docs/.git/hidden.md", "```blood,typo\n")
        external = self.fixture("outside.md", "```blood,typo\n")
        alias = self.root / "docs" / "link.md"
        alias.symlink_to(external)
        r = self.invoke("--list", self.root / "docs")
        self.assertEqual(r["counts"]["planned"], 1)
        self.invoke("--list", alias, expected=2)

    def test_no_runtime_by_default(self):
        path = self.fixture("quit.md", "```blood,run\nnamespace x\npub fn main() -> u8 { 7u8 }\n```\n")
        first = self.invoke(path)
        self.assertEqual(first["counts"]["checked"], 1)
        self.assertEqual(first["counts"]["ran"], 0)
        second = self.invoke("--run-trusted", path, expected=1)
        self.assertIn("runtime exit 7", second["results"][0]["detail"])

    def test_default_check_and_explicit_runtime(self):
        paths = (ROOT / "examples/quickstart.md", ROOT / "examples/comments.blood")
        default = self.invoke(*paths)
        self.assertEqual(default["counts"]["checked"], 3)
        self.assertEqual(default["counts"]["deferred"], 1)
        tested = self.invoke("--run-trusted", *paths)
        self.assertEqual(tested["counts"]["checked"], 2)
        self.assertEqual(tested["counts"]["ran"], 1)
        self.assertEqual(tested["counts"]["tested"], 1)
        self.assertIn("hello from docs", next(x["detail"] for x in tested["results"] if x["status"] == "ran"))

    def test_failed_test_and_empty_test(self):
        fail = self.fixture("red.md", "```blood,test\nnamespace x\ntest \"false\" { assert 1u64 == 2u64 }\n```\n")
        empty = self.fixture("noassert.md", "```blood,test\nnamespace x\nfn helper() -> u64 { 1 }\n```\n")
        self.invoke("--run-trusted", fail, expected=1)
        self.invoke("--run-trusted", empty, expected=1)
        r = self.invoke(fail, expected=1)
        self.assertEqual(r["counts"]["deferred"], 1)

    def test_diagnostics_map_markdown_line_and_column(self):
        p = self.fixture("bad.md", "# test\r\n  ```blood\r\n  namespace x\r\n  fn bad() -> u64 { \"wrong\" }\r\n  ```\r\n")
        r = self.invoke(p, expected=1)
        detail = r["results"][0]["detail"]
        self.assertIn("type_mismatch", detail)
        self.assertRegex(detail, r"bad\.md:4:\d+")

    def test_diagnostics_map_doc_comment_line(self):
        p = self.fixture("wrong.blood", "namespace src\n\n/// demo\n/// ~~~blood\n/// namespace x\n/// fn bad() -> u64 { \"wrong\" }\n/// ~~~\n")
        r = self.invoke(p, expected=1)
        self.assertRegex(r["results"][0]["detail"], r"wrong\.blood:6:\d+")

    def test_context_and_original_preservation(self):
        doc = self.fixture("api.md", "```blood,no_run\nnamespace docs\nfn sample() -> u64 { calc.add(2, 3) }\n```\n")
        source = self.fixture("src/calc.blood", "namespace calc\npub fn add(a: u64, b: u64) -> u64 { a + b }\n")
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}
        self.invoke(doc, expected=1)
        r = self.invoke("--context", self.root / "src", doc)
        self.assertEqual(r["context_files"], 1)
        self.assertEqual(r["counts"]["checked"], 1)
        after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_empty_fence_and_nonzero_gate(self):
        p = self.fixture("empty.md", "```blood\n  \n```\n")
        r = self.invoke(p, expected=1)
        self.assertEqual(r["results"][0]["detail"], "empty Blood code fence")

    def test_native_scanner_protocol_is_verified(self):
        p = self.fixture("valid.md", "```blood\nnamespace x\n```\n")
        fake = self.fixture("fake-core", "#!/bin/sh\nprintf 'block\\t1\\t3\\t0\\t1\\n'\n")
        fake.chmod(0o700)
        r = self.invoke("--list", "--core", fake, p, expected=2)
        self.assertIn("missing terminator", r["results"][0]["detail"])
        fake.write_text("#!/bin/sh\nprintf 'block\\t1\\t999\\t0\\t1\\nend\\n'\n")
        r = self.invoke("--list", "--core", fake, p, expected=2)
        self.assertIn("unexpected native scanner record", r["results"][0]["detail"])

    def test_subprocess_deadline(self):
        p = self.fixture("valid.md", "```blood\nnamespace x\n```\n")
        fake = self.fixture("slow-core", "#!/bin/sh\nsleep 4\n")
        fake.chmod(0o700)
        r = self.invoke("--list", "--core", fake, "--timeout", "1", p, expected=2)
        self.assertIn("timed out", r["results"][0]["detail"])

    def test_version_fail_closed(self):
        p = self.fixture("valid.md", "```blood\nnamespace x\n```\n")
        fake = self.fixture("compiler", "#!/bin/sh\nprintf 'blood 9.9.9\\n'\n")
        fake.chmod(0o700)
        r = self.invoke(p, compiler=str(fake), expected=2)
        self.assertIn("unsupported Blood compiler", r["results"][0]["detail"])
        empty = self.invoke(p, compiler="", expected=2)
        self.assertIn("executable not found", empty["results"][0]["detail"])

    def test_output_limit(self):
        p = self.fixture("valid.md", "```blood\nnamespace x\n```\n")
        fake = self.fixture("noisy-core", "#!/bin/sh\nhead -c 2097152 /dev/zero\n")
        fake.chmod(0o700)
        r = self.invoke("--list", "--core", fake, p, expected=2)
        self.assertIn("output exceeded", r["results"][0]["detail"])

    def test_more_than_200_fences_fail_closed(self):
        p = self.fixture("many.md", "```blood\nnamespace x\n```\n" * 201)
        self.invoke("--list", p, expected=2)


if __name__ == "__main__":
    unittest.main()
