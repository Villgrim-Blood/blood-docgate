#!/usr/bin/env python3
"""Check standalone documented Blood examples using a native Blood scanner."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

VERSION = "0.2.0-rc.1"
SUPPORTED = {"0.0.29", "0.0.30"}
PROJECT = Path(__file__).resolve().parent
MAX_FILE = 512 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_FILES = 1000
MAX_BLOCKS = 200
MAX_OUTPUT = 1024 * 1024
MAX_DETAILS = 64 * 1024
MAX_EXECUTABLE = 512 * 1024 * 1024
MODES = {1: "check", 2: "no_run", 3: "run", 4: "test", 5: "ignore"}
IGNORED_DIRS = {"build", "target", "node_modules", "vendor", "__pycache__"}
MANIFEST = 'Package {\n name: "doc_example"\n src: "src"\n caps: [.Stdio]\n test_caps: [.Stdio]\n}\n'


class ToolError(Exception):
    pass


@dataclass
class Group:
    lines: list[str]
    prefixes: list[int]
    offset: int  # number of physical document lines preceding this group


@dataclass
class Block:
    path: str
    line: int
    end_line: int
    mode: str
    code: str
    origins: list[tuple[int, int]]  # document line and removed ASCII columns


def safe_display(value: str) -> str:
    """Escape terminal controls; do not allow docs to emit terminal sequences."""
    return "".join(c if c in "\n\t" or c.isprintable() else f"\\u{ord(c):04x}" for c in value)


def limit_detail(value: str) -> str:
    if len(value) > MAX_DETAILS:
        return value[:MAX_DETAILS] + "\n[diagnostic truncated]"
    return value


def child_env(directory: Path) -> dict[str, str]:
    # Do not forward arbitrary variables or credentials to the trusted compiler.
    home = directory / "home"
    scratch = directory / "tmp"
    home.mkdir(exist_ok=True)
    scratch.mkdir(exist_ok=True)
    env = {
        "HOME": str(home),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_CONFIG_HOME": str(home / "config"),
        "TMPDIR": str(scratch),
        "PATH": os.environ.get("PATH", os.defpath),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "BLOOD_JOBS": "2",
        "BLOOD_TOOLCHAIN_AUTO": "0",
    }
    if os.environ.get("BLOOD_CC"):
        env["BLOOD_CC"] = os.environ["BLOOD_CC"]
    return env


def execute(argv: list[str], cwd: Path, timeout: float, data: bytes = b"", env_root: Path | None = None) -> tuple[int, str, str]:
    """Bounded capture and deadline; this is process hygiene, NOT a sandbox."""
    with (
        tempfile.TemporaryFile(dir=cwd) as inp,
        tempfile.TemporaryFile(dir=cwd) as out,
        tempfile.TemporaryFile(dir=cwd) as err,
    ):
        inp.write(data)
        inp.seek(0)
        try:
            proc = subprocess.Popen(
                argv, cwd=cwd, stdin=inp, stdout=out, stderr=err,
                env=child_env(env_root or cwd), start_new_session=True,
            )
        except OSError as exc:
            raise ToolError(f"could not start {Path(argv[0]).name}: {exc}") from exc
        deadline = time.monotonic() + timeout
        try:
            while True:
                size = os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size
                if size > MAX_OUTPUT:
                    raise ToolError("subprocess output exceeded 1 MiB")
                if proc.poll() is not None:
                    break
                if time.monotonic() >= deadline:
                    raise ToolError(f"subprocess timed out after {timeout:g}s")
                time.sleep(0.02)
        finally:
            # Best-effort cleanup of children that did not exit with the leader.
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        if os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size > MAX_OUTPUT:
            raise ToolError("subprocess output exceeded 1 MiB")
        out.seek(0)
        err.seek(0)
        return proc.returncode, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")


def executable(value: str) -> str:
    result = shutil.which(value)
    if result is None:
        raise ToolError(f"executable not found: {value}")
    return str(Path(result).resolve())


def collect(paths: list[str]) -> list[Path]:
    selected: set[Path] = set()
    for raw in paths:
        p = Path(raw)
        if p.is_symlink():
            raise ToolError(f"explicit symlink not supported: {p}")
        if p.is_file():
            if p.suffix.lower() not in {".md", ".markdown", ".blood"}:
                raise ToolError(f"unsupported input file: {p}")
            selected.add(p.resolve())
        elif p.is_dir():
            def onerror(exc: OSError) -> None:
                raise exc

            for root, dirs, files in os.walk(p, followlinks=False, onerror=onerror):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and
                                 d not in IGNORED_DIRS and not (Path(root) / d).is_symlink())
                for file in sorted(files):
                    f = Path(root) / file
                    if not file.startswith(".") and f.suffix.lower() in {".md", ".markdown", ".blood"}:
                        if f.is_symlink():
                            continue
                        if not f.is_file():
                            raise ToolError(f"non-regular input: {f}")
                        selected.add(f.resolve())
                    if len(selected) > MAX_FILES:
                        raise ToolError("file count limit exceeded (1000); select a smaller scope")
        else:
            raise ToolError(f"input not found: {p}")
    if len(selected) > MAX_FILES:
        raise ToolError("file count limit exceeded (1000)")
    return sorted(selected)


def read_doc(path: Path) -> tuple[str, bytes]:
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ToolError(f"input larger than 512 KiB: {path}")
    try:
        value = data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeError as exc:
        raise ToolError(f"invalid UTF-8: {path}") from exc
    if "\r" in value or "\0" in value:
        raise ToolError(f"bare CR or NUL not supported: {path}")
    return value, data


def groups(path: Path, value: str) -> list[Group]:
    lines = value.split("\n")
    if path.suffix.lower() != ".blood":
        return [Group(lines, [0] * len(lines), 0)]
    result: list[Group] = []
    active: Group | None = None
    for idx, line in enumerate(lines):
        match = re.match(r"^([ \t]*///)(?!/)( ?)", line)
        if match:
            if active is None:
                active = Group([], [], idx)
                result.append(active)
            active.lines.append(line[match.end():])
            active.prefixes.append(match.end())
        else:
            active = None
    return result


def result(path: str, line: int, mode: str, status: str, detail: str = "", end_line: int | None = None) -> dict:
    return {"path": path, "line": line, "end_line": end_line, "mode": mode,
            "status": status, "detail": limit_detail(detail)}


def scan(core: str, doc_path: str, group: Group, cwd: Path, timeout: float) -> tuple[list[Block], list[dict]]:
    source = "\n".join(group.lines).encode("utf-8")
    if b"```" not in source and b"~~~" not in source:
        return [], []
    rc, stdout, stderr = execute([core], cwd, timeout, source)
    if rc != 0:
        raise ToolError(f"native scanner failed ({rc}): {limit_detail(stderr)}")
    records = stdout.splitlines()
    if not records or records[-1] != "end":
        raise ToolError("native scanner protocol missing terminator")
    blocks: list[Block] = []
    failures: list[dict] = []
    last = 0
    for record in records[:-1]:
        fields = record.split("\t")
        try:
            if len(fields) == 3 and fields[0] == "error":
                lineno = int(fields[1])
                if not last < lineno <= len(group.lines) or fields[2] not in {"unknown-tag", "unclosed-blood-fence"}:
                    raise ValueError
                last = lineno
                failures.append(result(doc_path, group.offset + lineno, "fence", "failed", fields[2]))
            elif len(fields) == 5 and fields[0] == "block":
                start, end, indent, tag = map(int, fields[1:])
                if not last < start < end <= len(group.lines) or not 0 <= indent <= 3 or tag not in MODES:
                    raise ValueError
                last = end
                code_lines, origins = [], []
                for i in range(start, end - 1):
                    line = group.lines[i]
                    removed = min(indent, len(line) - len(line.lstrip(" ")))
                    code_lines.append(line[removed:])
                    origins.append((group.offset + i + 1, group.prefixes[i] + removed))
                blocks.append(Block(doc_path, group.offset + start, group.offset + end, MODES[tag],
                                    "\n".join(code_lines) + "\n", origins))
            else:
                raise ValueError
        except ValueError as exc:
            raise ToolError(f"unexpected native scanner record: {record!r}") from exc
    return blocks, failures


def remap(detail: str, block: Block, directory: Path, filename: str) -> str:
    # Compiler uses relative or absolute source path in diagnostics.
    relative = f"src/{filename}"
    locations = re.compile(r"(?:" + re.escape(str(directory / relative)) + "|" +
                           re.escape(relative) + r"):(\d+):(\d+)")
    def substitute(m: re.Match[str]) -> str:
        line, col = map(int, m.groups())
        if 1 <= line <= len(block.origins):
            physical, prefix = block.origins[line - 1]
            return f"{block.path}:{physical}:{prefix + col}"
        return m.group(0)
    return locations.sub(substitute, detail)



def load_context(source: str | None) -> list[tuple[Path, bytes]]:
    if source is None:
        return []
    root = Path(source)
    if not root.is_dir() or root.is_symlink():
        raise ToolError("--context must be a regular source directory")
    context: list[tuple[Path, bytes]] = []
    total = 0
    def onerror(exc: OSError) -> None:
        raise exc
    for folder, dirs, names in os.walk(root, followlinks=False, onerror=onerror):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in IGNORED_DIRS
                         and not (Path(folder) / d).is_symlink())
        for name in sorted(names):
            path = Path(folder) / name
            if not name.endswith(".blood") or name in {"package.blood", "workspace.blood"}:
                continue
            if path.is_symlink() or not path.is_file():
                raise ToolError(f"non-regular context source: {path}")
            with path.open("rb") as stream:
                data = stream.read(MAX_FILE + 1)
            if len(data) > MAX_FILE:
                raise ToolError(f"context file larger than 512 KiB: {path}")
            total += len(data)
            context.append((path.relative_to(root), data))
            if len(context) > MAX_FILES or total > MAX_TOTAL_BYTES:
                raise ToolError("context exceeds 1000 files or 16 MiB")
    if not context:
        raise ToolError("--context contains no Blood source files")
    return sorted(context)


def check_block(block: Block, compiler: str, trusted_run: bool, timeout: float, work: Path, context: list[tuple[Path, bytes]]) -> dict:
    def done(status: str, detail: str = "") -> dict:
        return result(block.path, block.line, block.mode, status, detail, block.end_line)
    if block.mode == "ignore":
        return done("ignored", "explicitly illustrative")
    if not block.code.strip():
        return done("failed", "empty Blood code fence")
    with tempfile.TemporaryDirectory(prefix="snippet-", dir=work) as folder:
        temp_root = Path(folder)
        directory = temp_root / "project"
        (directory / "src").mkdir(parents=True)
        filename = "snippet_tests.blood" if block.mode == "test" else "snippet.blood"
        (directory / "src" / filename).write_text(block.code, encoding="utf-8", newline="\n")
        (directory / "package.blood").write_text(MANIFEST, encoding="utf-8", newline="\n")
        for relative, data in context:
            dest = directory / "src" / "context" / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        args = [compiler, "--db", str(temp_root / "store"), "--no-color"]
        rel = f"src/{filename}"
        try:
            rc, stdout, stderr = execute(args + ["--json", "check", "--offline", rel], directory, timeout, env_root=temp_root)
            try:
                report = json.loads(stdout)
                if not isinstance(report, dict) or report.get("route") != "query-v2" or type(report.get("ok")) is not bool:
                    raise ValueError
                diagnostics = report.get("diagnostics", [])
                if not isinstance(diagnostics, list) or any(not isinstance(d, str) for d in diagnostics):
                    raise ValueError
            except (json.JSONDecodeError, ValueError):
                return done("error", f"invalid compiler check report (exit {rc})\n{stdout}\n{stderr}")
            if rc not in {0, 1} or (rc == 0) != report["ok"]:
                return done("error", f"inconsistent compiler verdict (exit {rc}, ok={report['ok']})\n{stdout}\n{stderr}")
            if not report["ok"]:
                detail = "\n".join(diagnostics) or str(report.get("message", "compiler rejected snippet without diagnostics"))
                # A compiler invocation/manifest refusal is not evidence of source drift.
                status = "failed" if diagnostics and not report.get("error") else "error"
                return done(status, remap(detail + ("\n" + stderr if stderr else ""), block, directory, filename))
            if block.mode == "test" and not trusted_run:
                return done("deferred", "check passed, but test bodies require --run-trusted")
            if block.mode in {"run", "test"} and trusted_run:
                command = ["run", "--offline", rel] if block.mode == "run" else ["test", "--offline", "--engine", "native", rel]
                rc, stdout, stderr = execute(args + command, directory, timeout, env_root=temp_root)
                if rc != 0:
                    return done("failed", remap(f"runtime exit {rc}\n{stdout}\n{stderr}", block, directory, filename))
                if block.mode == "test":
                    verdicts = re.findall(r"executed=(\d+) passed=(\d+) failed=(\d+) skipped=(\d+) refused=(\d+)", stdout + stderr)
                    if not verdicts:
                        return done("error", "compiler did not emit a recognized test verdict")
                    executed, passed, failed, skipped, refused = map(int, verdicts[-1])
                    if not executed or not passed or failed or refused:
                        return done("failed", "no successful test execution or refused/failed tests\n" + stdout + stderr)
                return done("ran" if block.mode == "run" else "tested", stdout + stderr)
            return done("checked", "typecheck passed; program not run")
        except ToolError as exc:
            return done("error", str(exc))



def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def capture_snapshot(core: str, paths: list[Path], context: list[tuple[Path, bytes]],
                     work: Path, timeout: float) -> tuple[list[Block], list[dict], dict]:
    """Read each document once; every matrix lane uses these exact extracted blocks."""
    selected: list[Block] = []
    failures: list[dict] = []
    documents = []
    total_bytes = 0
    for path in paths:
        value, raw = read_doc(path)
        total_bytes += len(raw)
        if total_bytes > MAX_TOTAL_BYTES:
            raise ToolError("total document size exceeds 16 MiB; select a smaller scope")
        display = os.path.relpath(path)
        documents.append({"path": display, "sha256": sha256(raw)})
        for group in groups(path, value):
            blocks, errors = scan(core, display, group, work, timeout)
            failures.extend(errors)
            selected.extend(blocks)
            if len(selected) + len(failures) > MAX_BLOCKS:
                raise ToolError("more than 200 Blood fences; select a smaller scope")
    # Hash path names and exact file bytes (including line endings) for provenance.
    # This identifies the input snapshot, not its author or authenticity.
    inputs = {"documents": documents, "context": [
        {"path": path.as_posix(), "sha256": sha256(data)} for path, data in context]}
    manifest = json.dumps(inputs, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    return selected, failures, {
        "sha256": sha256(manifest),
        "document_count": len(documents),
        "context_files": len(context),
    }


@dataclass(frozen=True)
class Toolchain:
    version: str
    executable: str
    sha256: str
    banner: str = ""


def executable_digest(path: str) -> str:
    """Record a local executable's identity and reject change while hashing."""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_EXECUTABLE:
                raise ToolError("compiler executable must be a regular file at most 512 MiB")
            total = 0
            while chunk := stream.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_EXECUTABLE:
                    raise ToolError("compiler executable exceeds 512 MiB")
                digest.update(chunk)
            after = os.fstat(stream.fileno())
        current = os.stat(path)
    except OSError as exc:
        raise ToolError(f"could not read compiler executable: {exc}") from exc

    def key(st: os.stat_result) -> tuple:
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    if key(before) != key(after) or key(after) != key(current):
        raise ToolError(f"compiler executable changed while hashing: {path}")
    return digest.hexdigest()


def parse_toolchains(specs: list[str]) -> list[Toolchain]:
    if not 2 <= len(specs) <= len(SUPPORTED):
        raise ToolError(f"--matrix requires 2 to {len(SUPPORTED)} explicit toolchain pairs")
    toolchains: list[Toolchain] = []
    labels: set[str] = set()
    identities: set[tuple[int, int]] = set()
    digests: set[str] = set()
    for spec in specs:
        label, sep, path = spec.partition("=")
        if not sep or label not in SUPPORTED or not path or "/" not in path:
            raise ToolError("matrix pair must be SUPPORTED_VERSION=EXPLICIT_PATH (absolute or relative with /)")
        if label in labels:
            raise ToolError(f"duplicate matrix version: {label}")
        try:
            resolved = str(Path(path).resolve(strict=True))
            st = os.stat(resolved)
        except (OSError, RuntimeError) as exc:
            raise ToolError(f"matrix executable not found for {label}: {path}") from exc
        if not stat.S_ISREG(st.st_mode) or not os.access(resolved, os.X_OK):
            raise ToolError(f"matrix executable is not a regular executable file: {path}")
        identity = (st.st_dev, st.st_ino)
        if identity in identities:
            raise ToolError("duplicate matrix executable (same file or link)")
        digest = executable_digest(resolved)
        if digest in digests:
            raise ToolError("duplicate matrix executable content")
        labels.add(label)
        identities.add(identity)
        digests.add(digest)
        toolchains.append(Toolchain(label, resolved, digest))
    return toolchains


def verify_toolchain(tc: Toolchain, work: Path, timeout: float) -> Toolchain:
    # Each version probe has its own temporary HOME and cache too.
    with tempfile.TemporaryDirectory(prefix="version-", dir=work) as folder:
        rc, version, stderr = execute([tc.executable, "--version"], Path(folder), timeout)
    banner = version.strip()
    match = re.fullmatch(r"blood (\d+\.\d+\.\d+)(?: [^\r\n]*)?", banner)
    if rc or not match or match.group(1) != tc.version:
        raise ToolError(f"matrix toolchain {tc.version} reports a different or invalid version: {limit_detail(banner + stderr)}")
    if executable_digest(tc.executable) != tc.sha256:
        raise ToolError(f"matrix executable changed during version validation: {tc.version}")
    return Toolchain(tc.version, tc.executable, tc.sha256, banner)


def matrix_status(checks: list[dict]) -> str:
    statuses = {check["status"] for check in checks}
    if statuses == {"checked"}:
        return "compatible"
    if statuses == {"failed"}:
        return "rejected"
    if statuses == {"deferred"}:
        return "deferred"
    if statuses == {"ignored"}:
        return "ignored"
    # Drift is a difference in actual compiler check disposition, not an
    # infrastructure error or a comparison of two prose diagnostics.
    if statuses <= {"checked", "failed", "deferred"} and "failed" in statuses and len(statuses) > 1:
        return "drift"
    return "error"


def matrix_main(args: argparse.Namespace) -> int:
    toolchains: list[Toolchain] = []
    rows: list[dict] = []
    tool_errors: list[str] = []
    snapshot = None
    try:
        if sys.platform != "linux" or os.uname().machine != "x86_64":
            raise ToolError("this release supports Linux x86_64 only")
        plan = parse_toolchains(args.matrix)
        core = executable(args.core)
        paths = collect(args.paths or ["."])
        context = load_context(args.context)
        with tempfile.TemporaryDirectory(prefix="blood-docgate-matrix-") as folder:
            work = Path(folder)
            selected, failures, snapshot = capture_snapshot(core, paths, context, work, args.timeout)
            # Complete the version preflight for all lanes before checking any block.
            toolchains = [verify_toolchain(tc, work, args.timeout) for tc in plan]
            for failure in failures:
                rows.append({**failure, "status": "fence_failed", "code_sha256": None, "checks": []})
            for block in selected:
                checks = []
                for tc in toolchains:
                    check = check_block(block, tc.executable, False, args.timeout, work, context)
                    checks.append({"version": tc.version, "status": check["status"], "detail": check["detail"]})
                rows.append({
                    "path": block.path, "line": block.line, "end_line": block.end_line,
                    "mode": block.mode, "status": matrix_status(checks), "detail": "",
                    "code_sha256": sha256(block.code.encode("utf-8")), "checks": checks,
                })
            # An executable swapped mid-run invalidates the comparison even
            # if the collected lane results look compatible.
            for tc in toolchains:
                if executable_digest(tc.executable) != tc.sha256:
                    raise ToolError(f"matrix executable changed during checks: {tc.version}")
    except (ToolError, OSError) as exc:
        tool_errors.append(limit_detail(str(exc)))
        # A global failure, including executable replacement, invalidates the
        # comparison. Preserve raw lane observations, but never label them compatible.
        for row in rows:
            if row["checks"]:
                row["status"] = "error"
                row["detail"] = "comparison invalidated by a tool-level error; lane observations are provisional"
    rows.sort(key=lambda r: (r["path"], r["line"], r["status"]))
    counts = {key: sum(row["status"] == key for row in rows) for key in
              ("compatible", "drift", "rejected", "deferred", "ignored", "fence_failed", "error")}
    no_verified_examples = counts["compatible"] == 0
    gate_failure = (counts["drift"] or counts["rejected"] or counts["fence_failed"]
                    or (counts["deferred"] and not args.allow_deferred)
                    or (no_verified_examples and not args.allow_empty))
    exit_code = 2 if tool_errors or counts["error"] else 1 if gate_failure else 0
    report = {
        "schema": "blood-docgate/matrix-v1", "version": VERSION,
        "toolchains": [{"version": tc.version, "banner": tc.banner, "executable_sha256": tc.sha256}
                       for tc in toolchains],
        "snapshot": snapshot, "comparison_complete": not tool_errors and not counts["error"],
        "allow_deferred": args.allow_deferred,
        "allow_empty": args.allow_empty, "counts": counts, "no_verified_examples": no_verified_examples,
        "results": rows, "tool_errors": tool_errors, "exit_code": exit_code,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print("BloodDocGate compiler compatibility matrix (check-only; no snippet runs)")
        for tc in toolchains:
            print(safe_display(f"  {tc.version}: {tc.banner} sha256={tc.sha256}"))
        if snapshot:
            print(f"Snapshot: {snapshot['sha256']} ({snapshot['document_count']} documents, {snapshot['context_files']} context files)")
        for row in rows:
            lanes = " | ".join(f"{check['version']} {check['status']}" for check in row["checks"])
            print(safe_display(f"{row['path']}:{row['line']}: {row['status'].upper()} [{row['mode']}] {lanes}".rstrip()))
            if row["detail"]:
                print(safe_display(row["detail"]))
            for check in row["checks"]:
                if check["status"] in {"failed", "error", "deferred"} and check["detail"]:
                    print(safe_display(f"  {check['version']}: {check['detail']}"))
        for error in tool_errors:
            print(safe_display(f"ERROR: {error}"))
        print("  ".join(f"{key}={count}" for key, count in counts.items() if count) or "no examples")
        if counts["deferred"] and not args.allow_deferred:
            print("Deferred test fences fail the matrix gate; --allow-deferred explicitly excludes them.")
        if no_verified_examples and not args.allow_empty:
            print("No compatible verified examples; --allow-empty is only for intentional empty scopes.")
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="Markdown or Blood files/directories (defaults to current directory)")
    parser.add_argument("--compiler", help="trusted Blood binary (default: BLOOD_BIN or blood on PATH)")
    parser.add_argument("--matrix", action="append", metavar="VERSION=PATH",
                        help="check-only compatibility matrix; repeat with distinct pinned compiler executables")
    parser.add_argument("--allow-deferred", action="store_true",
                        help="matrix only: permit deliberately unexecuted test fences")
    parser.add_argument("--core", default=str(PROJECT / "build" / "docgate-core"), help=argparse.SUPPRESS)
    parser.add_argument("--context", metavar="SOURCE_DIR", help="typecheck against copied dependency-free Blood sources")
    parser.add_argument("--run-trusted", action="store_true", help="execute only explicit run/test fences from trusted docs")
    parser.add_argument("--list", action="store_true", help="extract locations without invoking the compiler")
    parser.add_argument("--json", action="store_true", help="emit report JSON instead of human output")
    parser.add_argument("--allow-empty", action="store_true", help="allow no verified examples")
    parser.add_argument("--timeout", type=float, default=30, help="deadline per subprocess in seconds (1–180)")
    parser.add_argument("--version", action="version", version=f"BloodDocGate {VERSION}")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 180:
        parser.error("--timeout must be between 1 and 180 seconds")
    if args.context and (args.list or args.run_trusted):
        parser.error("--context is supported in check-only mode")
    if args.list and args.run_trusted:
        parser.error("--list and --run-trusted are mutually exclusive")
    if args.matrix is not None:
        if args.compiler is not None or args.list or args.run_trusted:
            parser.error("--matrix cannot be combined with --compiler, --list or --run-trusted")
        return matrix_main(args)
    if args.allow_deferred:
        parser.error("--allow-deferred requires --matrix")
    results: list[dict] = []
    compiler_version: str | None = None
    context: list[tuple[Path, bytes]] = []
    try:
        if sys.platform != "linux" or os.uname().machine != "x86_64":
            raise ToolError("this release supports Linux x86_64 only")
        core = executable(args.core)
        paths = collect(args.paths or ["."])
        context = load_context(args.context)
        with tempfile.TemporaryDirectory(prefix="blood-docgate-") as folder:
            work = Path(folder)
            compiler = None
            if not args.list:
                compiler = executable(args.compiler if args.compiler is not None else os.environ.get("BLOOD_BIN", "blood"))
                rc, version, stderr = execute([compiler, "--version"], work, args.timeout)
                match = re.match(r"blood (\d+\.\d+\.\d+)(?:\s|$)", version.strip())
                if rc or not match or match.group(1) not in SUPPORTED:
                    raise ToolError(f"unsupported Blood compiler: {version.strip()} {stderr.strip()}; expected 0.0.29 or 0.0.30")
                compiler_version = version.strip()
            selected, failures, _ = capture_snapshot(core, paths, context, work, args.timeout)
            results.extend(failures)
            for block in selected:
                if args.list:
                    status = "ignored" if block.mode == "ignore" else "planned"
                    results.append(result(block.path, block.line, block.mode, status, end_line=block.end_line))
                else:
                    assert compiler is not None
                    results.append(check_block(block, compiler, args.run_trusted, args.timeout, work, context))
    except (ToolError, OSError) as exc:
        results.append(result("", 0, "tool", "error", str(exc)))
    results.sort(key=lambda r: (r["path"], r["line"], r["status"]))
    counts = {key: sum(r["status"] == key for r in results) for key in
              ("checked", "ran", "tested", "ignored", "deferred", "planned", "failed", "error")}
    verified = counts["checked"] + counts["ran"] + counts["tested"] + counts["planned"]
    no_verified_examples = verified == 0
    empty = no_verified_examples and not args.allow_empty
    exit_code = 2 if counts["error"] else 1 if counts["failed"] or empty else 0
    report = {"schema": "blood-docgate/v1", "version": VERSION, "compiler": compiler_version,
              "list_only": args.list, "run_trusted": args.run_trusted, "context_files": len(context), "counts": counts,
              "no_verified_examples": no_verified_examples, "results": results, "exit_code": exit_code}
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        for r in results:
            where = f"{r['path']}:{r['line']}" if r["path"] else "tool"
            print(safe_display(f"{where}: {r['status'].upper()} [{r['mode']}]"))
            if r["detail"] and r["status"] in {"failed", "error", "deferred"}:
                print(safe_display(r["detail"]))
        print("  ".join(f"{key}={count}" for key, count in counts.items() if count) or "no examples")
        if empty:
            print("No verified examples; use --allow-empty only for intentional empty scopes.")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
