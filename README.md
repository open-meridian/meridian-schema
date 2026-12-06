# meridian-schema

The contract an [Open Meridian](https://open-meridian.com) plugin links: the
sidecar's gRPC service, the typed operations a plugin's roles may take, and the
metadata every bus message carries, with the code generation that turns them
into Rust and Python types.

A plugin talks only to its sidecar, and the sidecar builds every message that
goes onto the bus. So what a plugin needs from Open Meridian is small, and this
is all of it. The domain messages the runtime exchanges past the sidecar --
statements, holdings, instruments -- and the bus's envelope itself live in
[meridian-core](https://github.com/open-meridian/meridian-core), under its
licence.

Every message here is justified by a row in the project's function matrix,
which is in turn justified by a workflow step; [CLAUDE.md](CLAUDE.md) holds the
rules for changing one.

## Layout

    proto/meridian/v1/         the sidecar's service, and every message's metadata
    proto/meridian/plugin/v1/  the typed operations (PluginOperations)
    codegen/                   the generators: Rust bindings, bounds, typed operations, and the tables built from contract/
    gen/rust/                  generated crate, vendored
    gen/python/                generated package, vendored
    boundaries/                the boundaries a plugin builds within, generated
    contract/                  the contract bundle, generated

## Generating

    make codegen

Runs in a pinned container. The only prerequisite is Docker: a host `protoc` at
a different version produces subtly different output, so the host is never asked
to have one.

Generated files are vendored and reviewed like any other code, and are never
edited by hand. `make check-codegen` regenerates into a scratch directory and
fails on any difference, so a hand-edit is reverted by the gate rather than
surviving as a local divergence.

## Boundaries

`boundaries/` holds, as JSON, what a plugin author -- most often an agent --
builds within, beside the contract it describes:

| File | Holds |
|---|---|
| `roles.json` | the thirteen roles a plugin may hold, each with its persona, functional archetype, duties, what it leaves to which other role, whether it is an edge role, and its scope (the operations it may call, the queries it may ask and the deliveries it hears); the plugin-facing operations with the roles that hold each; what every plugin calls on its sidecar; the combinations a plugin commonly holds; people's access, which is never a role; the design philosophy a request must fit; the method from "I want to do this" to the least roles; and worked examples |
| `format.json` | the one entry format the data dictionary, a template's fields and a language's terms share, and the shape of each file |
| `behaviours.json` | each module's behaviour cases (SDK 0.35): what every SDK carrying a helper or a role's common logic does -- a value given inputs, steps on a fake clock, or the rows sent for a delivery -- each naming its subject by a path the same in every SDK, which each SDK vendors and runs in its own tests |
| `SHA256SUMS` | each file's digest |

The role entries say `proposed` until each is ruled. A role's scope is what
the contract at this revision grants; the SDK that vendors these files says
which contract version that is, and carries them to a plugin with the
`AGENTS.md` it scaffolds. The data dictionary (`fields.json`) follows.

They are generated from the project's design repository, never edited here:
`make check-boundaries` fails on a file that differs from its digest, is
missing, or is not listed.

## The contract bundle

`contract/` holds, as JSON, the tables that code in the platform's components
and SDKs is generated from: the bus topics and who publishes and subscribes to
each, the core components, what each broker credential, database login and
Kubernetes service account is granted, the database connections each component
opens, the status each refusal reason reaches a plugin with, the core MCP
tools, the constants, the reserved names, the fields the sidecar stamps, scopes
and directs, and the request operations. `descriptors.binpb` is this
repository's and meridian-core's protos as built, and `proto-comments.json`
their comments. `contract.json` holds the contract and bundle numbers and the
digest of every file here, of every file in `boundaries/` and of each proto as
built.

It is generated from the project's design repository, never edited here:
`make check-contract` fails on a file that differs from its digest, is missing
or is not listed, and on a `boundaries/` file or a proto that changed after the
bundle was built.

## Verification

    make ci-local

| Gate | Enforces |
|---|---|
| `contract-diff` | a commit changing a `.proto` or a guardrail declares it in a trailer |
| `check-codegen` | `gen/` matches a fresh generation |
| `check-pb-compiles` | the generated Rust crate builds |
| `check-pb-imports` | the generated Python package imports and round-trips |
| `check-boundaries` | `boundaries/` is what was generated, unedited |
| `check-contract` | `contract/` is what was built, unedited, and agrees with `boundaries/` |
| `check-typed-operations` | `operations.proto` is what the contract bundle and `boundaries/` generate |
| `check-broker-tables` | the broker-tables generator refuses each planted error |
| `check-refusals` | the refusals generator refuses each planted error |
| `check-bus-tables` | the bus-tables generator refuses each planted error |
| `check-constants` | the constants generator refuses each planted error |
| `check-database-rights` | the database-rights generator refuses each planted error |
| `check-kubernetes-rights` | the Kubernetes-rights generator refuses each planted error |
| `check-core-tools` | the core-tools generator refuses each planted error |
| `check-breaking` | `proto/` breaks the wire only as `proto/expected-breaks.txt` lists |
| `ci-mirror-check` | every CI job is reproducible by `ci-local` |

`make install-hooks` makes `git push` run it first.

## Releasing

Nothing is published: a consumer takes this repository at a commit.
meridian-core names one in its `Cargo.toml`, and meridian-python vendors
`gen/python` at the revision its Makefile's `SCHEMA_REV` names, so a change
here reaches a plugin when those move. Within a version, changes only add.

## Consuming

Rust, as a git dependency on this repository at a commit (crate `meridian-pb`,
in `gen/rust`):

```rust
use meridian_pb::v1::sidecar_service_client::SidecarServiceClient;
use meridian_pb::plugin::v1::plugin_operations_client::PluginOperationsClient;
```

Python, with `gen/python` on the path:

```python
from meridian.v1 import sidecar_pb2, sidecar_pb2_grpc
from meridian.plugin.v1 import operations_pb2, operations_pb2_grpc
```

A plugin written in Python does not need even this: it uses the
[Python SDK](https://github.com/open-meridian/meridian-python), which links it
for them, and `meridian plugin new` starts one from its reference plugin. The
operations are documented at
[open-meridian.dev](https://open-meridian.dev/api/typed-operations/).

## Licence

Apache-2.0, so that a plugin vendor links it and keeps their plugin. See
[LICENSE](LICENSE) and [NOTICE](NOTICE).
