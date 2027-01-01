# Release verification

BloodDocGate 0.1.0-rc.1 was exercised on Linux x86_64 with the SHA-256-pinned official Blood 0.0.29 and 0.0.30 release binaries, Python, and Clang 19.1.7.

Per compiler version, the local release test consists of:

- 5 native scanner unit tests (mode classification, delimiter rules, indentation, and rejection).
- 20 CLI integration tests spanning actual positive/negative compiler checks, trusted runtime and native assertion execution, document locations, local source context, preserved originals, invalid input, bounds, process timeout, scanner protocol and unsupported compiler rejection.
- README's own checked, native-tested, and deliberately ignored examples.

Commands from the project root (with an absolute BLOOD_BIN and suitable BLOOD_CC):

```sh
bash scripts/build.sh
"$BLOOD_BIN" test --offline --engine native core/fences_tests.blood
python3 -m unittest discover -s tests -v
python3 docgate.py --run-trusted README.md
```

This is local execution evidence, not a claim that an independently hosted CI run has completed. CI repeats the steps against both exact compiler versions. No macOS, Windows, other compiler versions, or full project dependency graph support is claimed.
