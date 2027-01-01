# Security policy

BloodDocGate is experimental. It is a documentation checker, **not a sandbox or security audit**.

## Threat model

Only provide compiler and native scanner binaries you trust. `--list` extracts coordinates without invoking the compiler. Default check mode invokes Blood with an offline flag and a synthetic package. The compiler may evaluate code at compile time. Explicit `--run-trusted` runs tagged documentation code/tests as the current OS user. Never use either compiler mode for untrusted docs on a sensitive machine or workstation with access to confidential files. Run third-party contribution checks in a disposable isolated environment without secrets.

The matrix is strictly check-only and compares trusted compiler executables against one captured input. It records local executable digests and checks for changes, but does not authenticate the compiler, its supporting files, or the source; compiler-time evaluation remains possible. Never interpret a compatible result as a security approval.

Each snippet receives a temporary source package, store, HOME, cache and input/output files. The launcher does not pass arbitrary environment variables and uses argument arrays rather than shell expansion. Process deadlines and bounded capture reduce accidental hangs; they do not prevent filesystem access, network access, process escape, or malicious compiler behavior. The context source-copy feature is not dependency resolution and must only receive trusted sources.

## Reporting

Use GitHub's private vulnerability reporting feature if enabled in the repository's Security tab. If it is unavailable, open a minimal public issue asking for a private contact without exposing exploit details, data, credentials or affected private paths. Include Blood version, operating system, reproduction scope, and observed impact. Avoid posting secrets or raw sensitive compiler diagnostics.

Current experimental supported versions: Blood 0.0.29 and 0.0.30 on Linux x86_64.
