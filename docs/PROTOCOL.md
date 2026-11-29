# Job protocol, version 1

One controller sends jobs to workers. A worker is one Python file that uses only the standard library. The results repository has [a TLA+ model of this document](https://github.com/bvolpato/badstate-results/tree/main/systems/badstate-protocol), and a check that compares real logs with it.

## Roles

| Role | Does | Does not |
| --- | --- | --- |
| Controller | Leases jobs, polls, records, and derives verdicts | Run checkers |
| Worker | Stores blobs, installs tools, and starts runners | Decide anything |
| Runner | Runs the steps of one job in a sandbox | Talk to the controller |

One lock file allows one controller per machine.

## Job

A job is canonical JSON: sorted keys, no spaces, UTF-8, and no floating-point numbers. Its ID is the SHA-256 of that text.

| Field | Meaning |
| --- | --- |
| `protocol` | `1` |
| `engine` | The engine that interprets the result |
| `inputs` | Files: `path`, `sha256`, and optional `unpack` or `exec` |
| `tools`, `tool_versions` | Pinned toolchains by name and version |
| `needs` | Labels that a host must have, such as `cc` |
| `steps` | Commands in order: `argv`, `env`, `net`, `timeout_s`, `allow_failure` |
| `limits` | `wall_s`, `cpus`, `memory_mb` |
| `collect` | Output files to return |
| `cache` | A key for a build cache that survives jobs |
| `salt` | Separates otherwise equal jobs, such as seeds |

The ID does not contain the platform. Two hosts therefore answer the same question, and their results can be compared. The result names the platform and the digest of each tool.

`{job}`, `{cache}`, and `{tool:NAME}` in a command become paths on the host.

## Requests

Each request starts the worker once. It reads JSON from stdin and writes JSON to stdout. `put` reads a tar stream, and `fetch` writes one.

| Request | Effect | Repeated call |
| --- | --- | --- |
| `hello` | Reports platform, load, sandboxes, tools, and attempts | Same |
| `have` | Lists missing blobs | Same |
| `put` | Stores blobs. The digest must match the name | No effect |
| `tool-install` | Downloads a pinned tool, checks its digest, and unpacks it | No effect |
| `submit` | Starts each attempt ID once | Returns its state |
| `status` | Reports `running`, `done`, `failed`, `lost`, or `unknown`. `lost` means that the runner is certainly gone and left no result | Same |
| `fetch` | Returns results and outputs of finished attempts | Same |
| `ack` | Deletes attempts | No effect |
| `cancel` | Stops attempts | No effect |
| `gc` | Deletes old blobs and caches | No effect |

## States of an attempt

```text
leased -> running -> recorded -> (ack)
   |         |          ^
   +---------+-> lost --+      a late result still counts
   +---------+-> failed -> (ack)
```

## Rules

1. The queue gives a job to a host at most once at a time, and to no more hosts than it needs.
2. A result enters the queue at most once, and only for its own job.
3. A worker deletes an attempt only after the queue has recorded it, or after the worker reported that no result can come.
4. Confirmations count different hosts. They do not count results.
5. After a restart, and after each error of a host, the controller asks the worker what it has. It adopts running and finished attempts, ends attempts whose runner died, and finishes deletions.
6. A job that fails three times ends.

Rules 2 and 3 are claim BP-001. Rule 4 comes from BP-004. Rule 5 comes from BP-002, which found faults in the first versions. The results repository has these claims.

## Load

The scheduler reads the load of each host. It uses only the CPUs that other work leaves free, up to `max_load` of the machine. `min_slots` keeps some slots on your own machine. Steps run with a low priority.

## Sandbox

| Platform | Sandbox | Network | Files |
| --- | --- | --- | --- |
| Linux | `bwrap` | None. A fetch step can ask for it | The job, its cache, its tools, and system directories |
| macOS | `sandbox-exec` | No outbound. A process can listen | No home directories except the job, its cache, and tools |
| Other | `none` | Not limited | Not limited |

A job has a clean environment and no credentials. Each result names its sandbox. Use `none` only for code that you trust.

The macOS sandbox protects less than `bwrap`: a job can read most system files.

## Known gaps

- A job that leaves a directory with mode `000` that is not empty blocks the deletion of its attempt. The walk in `make_writable` cannot list that directory.
- An attempt that cannot be deleted keeps its host in the active state. A run then does not return early if another job has no second host.
- A run can return early after it lost a host. The other hosts were idle by then, so the job stays open. Run the check again.
- Two confirmations on one platform do not cover another platform. All hosts so far are arm64.
