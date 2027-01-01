# Contributing

Thank you for improving real documentation quality in the Blood ecosystem.

1. Open an issue containing a minimal **non-sensitive** Markdown or Blood doc-comment fixture, expected output, actual JSON report and compiler version.
2. Keep changes scoped to the native scanner, CLI, or documentation; avoid copying unrelated project code.
3. Build the scanner with supported Blood 0.0.29 and 0.0.30. Run `python3 -m unittest discover -s tests -p test_docgate.py -v` per version. Set explicit `DOCGATE_MATRIX_29` and `DOCGATE_MATRIX_30` executable paths and run `python3 -m unittest discover -s tests -p test_matrix.py -v` to verify real compatibility; do not count skipped real-compiler cases as passed.
4. Add a regression covering the changed behavior, including negative cases. Do not mark ignored, deferred or merely parsed snippets as executed assertions.
5. Update documentation, changelog and known limitations as appropriate.

By contributing code, you agree to its distribution under the repository's MIT license. For vulnerabilities use the route described in SECURITY.md.
