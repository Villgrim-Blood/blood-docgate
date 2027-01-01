# Quickstart example

A standalone typechecked helper:

```blood,no_run
namespace docs
fn double(n: u64) -> u64 { n * 2 }
```

A runnable example (requires --run-trusted):

~~~blood,run
namespace docs
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("hello from docs\n")?
}
~~~

A test fence (requires --run-trusted to execute assertions):

```blood,test
namespace docs
test "addition" { assert 1u64 + 1u64 == 2u64 }
```

A deliberately incomplete illustration:

```blood,ignore
fn incomplete(...) -> ...
```
