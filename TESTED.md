# Release verification

BloodDocGate 0.2.0-rc.1 adds the check-only compiler compatibility matrix to
the verified public v0.1.0-rc.1 baseline. It is exercised on Linux x86_64
with the SHA-256-pinned official Blood 0.0.29 and 0.0.30 release binaries,
Python, and Clang 19.1.7.

The local single-version release test for **each** compiler consists of:

- 5 native scanner unit tests (mode classification, delimiter rules, indentation, and rejection).
- 20 CLI integration tests spanning actual positive/negative compiler checks, trusted runtime and native assertion execution, document locations, local source context, preserved originals, invalid input, bounds, process timeout, scanner protocol and unsupported compiler rejection.
- README's own checked, native-tested, and deliberately ignored examples.

The dedicated dual-version test consists of 15 matrix CLI tests: 12 synthetic fault/edge-case scenarios and 3 real tests using **both** pinned compilers. This includes the check-only ownership fixture: two genuine 0.0.29-accepted / 0.0.30-rejected examples, a compatible control and a rejected control. Both compiler builds are tested in the local API scenario. No synthetic verdict is represented as a real compiler result.

Commands from the project root (with absolute BLOOD_BIN, appropriate BLOOD_CC and both compiler releases installed):

```sh
# Repeat for Blood 0.0.29 and 0.0.30.
bash scripts/build.sh
"$BLOOD_BIN" test --offline --engine native core/fences_tests.blood
python3 -m unittest discover -s tests -p test_docgate.py -v
python3 docgate.py --run-trusted README.md

# One additional dual-compiler matrix job.
export DOCGATE_MATRIX_29="$PWD/.toolchains/0.0.29/blood"
export DOCGATE_MATRIX_30="$PWD/.toolchains/0.0.30/blood"
export BLOOD_BIN="$DOCGATE_MATRIX_30"
bash scripts/build.sh
python3 -m unittest discover -s tests -p test_matrix.py -v
```

Real matrix integration tests require both explicit toolchain variables.
The dedicated CI workflow sets them; skipped cases from an incomplete
local setup do not count as validation.

This is local execution evidence, not a claim that independently hosted
CI for this release has completed. No macOS, Windows, other compiler
versions, full-project dependency support, or runtime compatibility proof
is claimed.
