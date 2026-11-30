# Engine `cargo`: a Rust program

Use it for Rust code with dependencies, and for Loom. Cargo fetches exactly what `Cargo.lock` names, and then builds and runs without a network.

Config: `target` (`bin:NAME` or `example:NAME`), `args`, `constants` (become `--name=value`), `features`, `default_features`, `rustflags`, `wall_s`, and the source:

- `crate: harness/mycrate` is a crate of the system, with `Cargo.toml`, `Cargo.lock`, and `src/`. `slice: {files: {src/queue.rs: src/queue.rs}}` copies files of the pinned source into it.
- `pinned: true` is the whole source. `overlay: {examples/check.rs: harness/check.rs}` adds a file. Its `Cargo.lock` must be in the source.

`slice.patch` edits a copied file in a control, and `commit` selects another version of the source.

The program prints the same `BADSTATE {...}` line as a Python harness. You cannot run Cargo here, so use `crate` only without dependencies, with this `Cargo.lock`:

```toml
version = 3

[[package]]
name = "mycrate"
version = "0.0.0"
```
