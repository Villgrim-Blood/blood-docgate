# BloodDocGate

**Documentation examples that fail before your users do.**

BloodDocGate extracts fenced Blood examples from Markdown and `///` doc comments, checks them with a pinned real Blood compiler, and reports errors at the original documentation location. The fence scanner is implemented in Blood; a small Python standard-library launcher handles files, isolated compiler workspaces, deadlines, and reporting.

Blood changes rapidly before 1.0. A code sample that worked yesterday can become misleading tomorrow even while the project's separate test suite stays green. BloodDocGate checks the text readers actually see instead of asking maintainers to keep a duplicate test file in sync.

This is an independent, experimental companion for the feature request [anomalyco/blood#14547](https://github.com/anomalyco/blood/issues/14547), not an official `blood test --doc` implementation. It provides a usable subset today without modifying the compiler.

## Quick start

Supported and tested: **Blood 0.0.29 and 0.0.30, Linux x86_64**, Python 3.10+ and Clang 16+ (tested with Clang 19). The first-party compiler's release requirements also apply. Other operating systems and compiler versions are not validated by this release.

Install Clang/LLD using your system package manager, and run the following from a checkout:

```sh
git clone https://github.com/Villgrim-Blood/blood-docgate.git
cd blood-docgate
bash scripts/bootstrap-linux.sh 0.0.30
export BLOOD_BIN="$PWD/.toolchains/0.0.30/blood"
# Set BLOOD_CC=/path/to/clang if necessary.
bash scripts/build.sh
python3 docgate.py examples/quickstart.md examples/comments.blood
```

The bootstrap downloads only the selected official Blood release, checks its pinned SHA-256 digest, and extracts locally. No installation script is executed and no shell profile or global package state is changed. Existing toolchains can also be used by specifying an absolute `BLOOD_BIN` path.

Discover examples without starting a compiler:

```sh
python3 docgate.py --list README.md docs/ src/
```

For a real documentation check, choose files that exist in your project:

```sh
python3 docgate.py --json README.md docs/ src/
```

Explicit files or directories are accepted; directories are traversed in sorted order. With no paths, the current directory is scanned. Supported extensions are `.md`, `.markdown`, and `.blood`. Dot directories, build/target, vendor, node_modules, and symlinks found during traversal are excluded. An explicitly supplied symlink is rejected.

## Example conventions

The native scanner recognizes top-level Markdown fences with three or more matching backticks or tildes, indented by at most three spaces. In Blood files it scans each consecutive group of `///` comment lines, removing the comment prefix and one conventional space. Matching closing delimiters must be at least as long as the opener.

| Fence language | Default | With `--run-trusted` |
|---|---|---|
| `blood` | Typecheck | Typecheck |
| `blood,no_run` | Typecheck | Typecheck |
| `blood,run` | Typecheck | Typecheck, run the explicit standalone main |
| `blood,test` | Typecheck ordinary definitions; test body is **deferred** | Execute native Blood tests |
| `blood,ignore` | Ignore illustrative snippet | Ignore |

A single space instead of a comma before a supported tag also works. Unrecognized Blood tags and unclosed Blood fences fail rather than silently disappear. A non-Blood fenced block can contain apparent Blood fences without causing them to be checked.

A normal standalone example is a complete source file with a namespace:

```blood,no_run
namespace docs
fn double(n: u64) -> u64 { n * 2 }
```

A runtime assertion can be part of the documentation itself:

```blood,test
namespace docs
test "small addition" { assert 1u64 + 1u64 == 2u64 }
```

Explicitly illustrated fragments do not have to compile:

```blood,ignore
fn omitted_body(...) -> ...
```

Only use `--run-trusted` with documentation whose code you have reviewed. It permits execution **only** for `blood,run` and `blood,test` tags; it does not execute the plain or no_run fences. A run fence checks process exit status, not expected stdout. For assertions, prefer test fences. Test-only documentation is reported as deferred and cannot on its own produce a successful check-only run.

```sh
python3 docgate.py --run-trusted examples/quickstart.md examples/comments.blood
```

## Check against a local API

A dependency-free project with existing Blood source can be checked using a copied source tree, without editing the real project.

```sh
python3 docgate.py --context examples/context examples/context-demo.md
```

`--context SOURCE_DIR` copies regular `.blood` source files into each temporary synthetic package. It deliberately does **not** copy your package/workspace manifest, lockfile, other file types, hidden directories, symlinks, or resolve external dependencies. It supports simple local namespace/API references; it is not equivalent to testing a full package with its own build configuration. Context mode is check-only in this release. A source directory with unresolved package imports will fail explicitly.

## See what broke

If an example contains a type mismatch, the first column of the report identifies the fence and compiler diagnostics are remapped to the physical source line. For example, given a bad helper on line 4 of a Markdown document, a report is shaped like:

```text
bad.md:2: FAILED [check]
[check] rejected type_mismatch: ... at bad.md:4:...
failed=1
```

Remapped path, line, and column refer to the original file; for tab-indented doc comments or compiler caret excerpts, treat the original line as authoritative and columns as best effort. Unmapped compiler/context diagnostics remain intact in the report.

`--json` writes a machine-readable report to stdout, including:

- A versioned `blood-docgate/v1` report schema and exact compiler version.
- Per-fence source path, opening/closing line, mode, status, and bounded detail.
- Counts of checked, ran, tested, ignored, deferred, planned, failed, and error.
- An explicit exit code and a flag when there are no verified examples.

Exit statuses:

| Code | Meaning |
|---|---|
| 0 | Selected checks succeeded (or list discovery completed), with at least one verified/planned non-ignored example |
| 1 | A fence is malformed, a compiler check/test/run failed, or the scope contains no verified/planned examples |
| 2 | Invocation, input limits, missing/unsupported compiler, invalid protocol, timeout or another tool-level error |

`--allow-empty` explicitly permits intentional empty or ignored-only scopes; it never suppresses check or tool failures.

## CI

The checked-in workflow builds the native scanner from source and runs the real CLI regression suite in a matrix across the two supported Blood compiler releases. You can reproduce a job locally:

```sh
bash scripts/bootstrap-linux.sh 0.0.29
export BLOOD_BIN="$PWD/.toolchains/0.0.29/blood"
bash scripts/build.sh
python3 -m unittest discover -s tests -v
```

A typical project CI command then checks its selected docs:

```sh
python3 /path/to/blood-docgate/docgate.py README.md docs/
```

Read [SECURITY.md](SECURITY.md) before invoking a compiler on third-party or pull-request content. The included workflow uses the ordinary pull_request event with read-only permissions and no persisted checkout credentials; it does not use pull_request_target.

## Design & limitations

- The native Blood scanner owns fence matching, mode classification, unclosed/unknown-tag detection, and source-coordinate emission. The Python launcher owns traversal, doc-comment prefix stripping, compiler invocation, and remapping. It uses no PyPI dependencies.
- Each block is a separate synthetic package with a sanitized environment and separate temporary store/cache, deleted after the operation; original files are never edited and no remote dependencies are installed by the launcher.
- This is a deliberately bounded subset of Markdown fencing, not a full Markdown parser. Blockquotes, nested lists requiring more than three leading spaces, indented code blocks, HTML comment state, and full Blood lexical parsing of doc-comment-looking lines are not supported. Use standalone top-level fences. A literal string containing lines beginning with `///` may be misidentified as comments.
- Only complete, standalone Blood source is checked by default. Partial expressions and snippets requiring implicit imports or arbitrary dependency manifests need rewriting, explicit ignore, or future upstream integration. Context mode supports dependency-free local APIs only.
- `blood check` is a typecheck, not a link or runtime proof. Blood compilers may defer test bodies; use explicit `blood,test` and trusted execution to validate assertions. Plain fences containing test bodies may not have those bodies checked by the compiler.
- The parser limits each document/context file to 512 KiB, overall docs/context to 16 MiB each, file counts to 1000 each, and whole scans to 200 Blood fences. Child output is capped at 1 MiB and timeouts default to 30 seconds per process (configurable 1–180). These are resource hygiene, not adversarial sandboxing.
- No compiler plugin API is assumed. Compatibility is exact-version and the output protocol deliberately fails closed on inconsistent scanner output. Future compiler releases need renewed validation.
- Checking may run compiler-time evaluation. Neither a temporary directory, an offline flag nor capabilities form a complete OS security boundary. **Never compile or execute untrusted documentation on a sensitive host.** Use an isolated disposable VM for external PRs; list-only mode avoids invoking the compiler.

## Contribute

Reproduce issues with minimal, non-sensitive Markdown or doc-comment examples, including exact compiler version and the JSON report. See [CONTRIBUTING.md](CONTRIBUTING.md). For security vulnerabilities, refer to [SECURITY.md](SECURITY.md).

License: MIT. Independent of Anomaly; Blood and its compiler are separate projects under their own license.
