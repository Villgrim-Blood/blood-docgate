# Deliberately version-sensitive check-only fixture

These standalone examples demonstrate the ownership changes described in the
[Blood 0.0.30 release notes](https://github.com/anomalyco/blood/releases/tag/v0.0.30).
Do not execute them. In the first two fences, 0.0.29 accepts a source pattern
that 0.0.30 correctly rejects; neither acceptance nor this check is a safety proof.

```blood,no_run
namespace docs.drift
struct Samples { readings: [u64; 8], receipts: Vec<u64> }
fn total(readings: [u64; 8], extra: u64) -> u64 { readings[0] + extra }
fn example(rows: Vec<Samples>) -> u64 {
    let current = rows[0]
    total(current.readings, { current = rows[1]; 8u64 })
}
```

```blood,no_run
namespace docs.drift
struct Packet { bytes: [u8], levels: [u64; 2] }
enum Input { Present { packet: Packet }, Empty { code: u64 } }
fn example(payload: [u8], fallback: [u64]) -> u64 {
    let item = Input.Present { packet: Packet { bytes: payload, levels: [2u64, 9u64] } }
    let selected: [u64] = match item {
        Input.Present { packet } => packet.levels[0..1],
        Input.Empty => fallback
    }
    selected[0]
}
```

A compatible control:

```blood,no_run
namespace docs.control
fn scale(n: u64) -> u64 { n * 2 }
```

An intentionally invalid type mismatch control:

```blood,no_run
namespace docs.control
fn rejected() -> u64 { "wrong type" }
```
