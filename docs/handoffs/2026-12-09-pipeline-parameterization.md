# Pipeline parameterization handoff

Status: plan

The `docs/pipeline-parameterization` branch records the Dec 9 decision for PIPE-PARAMS and RUN-PARAMS. It is a documentation branch for 1.x implementation planning. The goal is to reuse one reviewed pipeline across scheduled jobs and clients by binding each run's inputs before compilation.

The [parameterization plan](../roadmap/pipeline-parameterization.md) includes a complete retail pipeline, its values file, and CLI-only, file-only, and override commands. The [config roadmap](../roadmap/groups/config.md) records the two steps.

1. Add repeatable `--param NAME=VALUE` options to pipeline-loading commands. Use one typed resolver for YAML and `.decoy`, then validate the concrete configuration. In `.decoy`, `param name` declares a required input and `param name = value` one with a default. `let` stays a fixed value set by the author and is never overridable. The receiving field determines its type. The initial scope covers source and target locations and masking secret references.
2. Add `--param-file PATH` for a single file of `name=value` assignments, one per line. Feed it through the same resolver. CLI values override file values, and file values override inline defaults. Reject duplicates within each input layer.

Use the resolved retail example as a starting point for acceptance coverage. Verify that equivalent CLI and file bindings compile to the same configuration and that run evidence identifies the effective inputs under the existing secret-handling rules. The sample compiled after manual substitution with the current compiler. The new syntax and CLI flags are pending implementation.

For dated database exports, scheduled jobs can discover a file externally and pass its exact location. The [connector roadmap](../roadmap/groups/connect.md) links native regex discovery to SRC-PREFIX. Direct S3 reads depend on CLI-CLOUD. Native discovery should specify the match policy and record the object keys it reads. A target name remains a concrete destination that can be parameterized and, with a future naming rule, validated.
