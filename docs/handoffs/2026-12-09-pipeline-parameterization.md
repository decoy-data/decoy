# Pipeline parameterization handoff

The `docs/pipeline-parameterization` branch records the Dec 9 decision for PIPE-PARAMS and RUN-PARAMS. It is a documentation branch for 1.x implementation planning. The goal is to reuse one reviewed pipeline across scheduled jobs and clients by binding each run's inputs before compilation.

The [parameterization plan](../roadmap/pipeline-parameterization.md) includes a complete retail pipeline, its values file, and both command forms. The [config roadmap](../roadmap/groups/config.md) records the two steps.

1. Add repeatable `--param NAME=VALUE` options to pipeline-loading commands. Use one typed resolver for YAML and `.decoy`, then validate the concrete configuration. The initial scope covers source and target locations and masking secret references.
2. Add `--param-file PATH` for a single YAML map of values. Feed it through the same resolver. Check the optional pipeline name and reject duplicate assignments across the file and CLI.

Use the resolved retail example as a starting point for acceptance coverage. Verify that equivalent CLI and file bindings compile to the same configuration and that run evidence identifies the effective inputs under the existing secret-handling rules. The sample compiled after manual substitution with the current compiler. The new syntax and CLI flags are pending implementation.

For dated database exports, scheduled jobs can discover a file externally and pass its exact location. The [connector roadmap](../roadmap/groups/connect.md) links native regex discovery to SRC-PREFIX. Direct S3 reads depend on CLI-CLOUD. Native discovery should specify the match policy and record the object keys it reads. A target name remains a concrete destination that can be parameterized and, with a future naming rule, validated.
