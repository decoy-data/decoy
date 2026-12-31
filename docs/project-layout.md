# Project layout

Status: current

A Decoy project is one folder, recommended per client. Pipelines, their outputs and the local
record library live inside it, so one client's work can be handed over, archived or deleted as
one folder. Names are unique per project only.

```text
acme/
  decoy.yaml                      the project marker (kind: decoy-project/v1)
  pipelines/
    members-mask/pipeline.decoy   one folder per pipeline; the folder name is the pipeline name
  out/
    .gitignore                    holds `*`: outputs can contain row values
    members-mask/
      PIPELINE                    the YAML this name belongs to
      LATEST                      the latest clean run id
      current -> <run-id>         a link to it (not on Windows)
      <run-id>/members.masked.csv one run's outputs, mode 0700
  .decoy/                         records, job logs and scratch (git-ignored where needed)
```

## Make a project and a pipeline

```console
$ decoy project new acme
$ cd acme
$ decoy init members-mask --source ~/data/members.csv --has-header
# Read pipelines/members-mask/pipeline.decoy. Check each rule that ends with `?`, then delete the `?`.
$ export DECOY_MASK_SECRET=$(python -c "import secrets; print(secrets.token_hex(32))")
$ decoy run members-mask
```

`run` refuses a pipeline that still has a rule with a `?` (`lang.unreviewed`). Some rules need a
mask secret. Keep it: a new secret gives new masked values (`decoy explain keys`).

`decoy project new DIR` makes the folder, the marker, `pipelines/`, `out/` and `.decoy/`. Run it
again and it fills in only what is missing. It refuses your home folder, a parent of it and `/`.

`decoy init NAME [--source FILE] [--preset P]` writes `pipelines/NAME/pipeline.decoy`, or
`pipeline.yaml` with `--yaml`. The one other case that writes `pipeline.yaml` is the `generate`
preset with a data file as its source, which also writes the file's snapshot beside it:

```console
$ decoy init members-gen --source ~/data/members.csv --preset generate --has-header
```

The rules for `NAME` and the source:

- `NAME` follows the pipeline name rule: 1 to 64 letters, digits, `_`, `.` or `-`, starting with
  a letter or digit. An invalid name exits 1 with `layout.pipeline_name_invalid`.
- An existing file as the first argument is the source, and the pipeline is named after its file
  stem: `decoy init data.csv --has-header` writes `pipelines/data/pipeline.decoy`. A CSV needs
  `--has-header` or `--no-header`.
- Give each column of a CSV its own name. For example, a blank header becomes `Unnamed: 0` (the
  column's position, from 0) and a repeated one `email.1`; a name that is already taken gets the
  next free number. The output has these names too. A DuckDB source names such columns its own way
  (`column0`, `email_1`), so write the pipeline from the source that you run.
- The source path is written relative to the pipeline's folder when the file is inside the
  project (`../../data/members.csv`), and as an absolute path when it is not.
- The target is the bare file name `<stem>.masked.<ext>`. `run` places it in the run folder, so
  the pipeline holds no output path to edit.
- No `name:` key is written. The folder is the name.
- An existing pipeline file is replaced only with `--yes`; `--json` and `--quiet` refuse
  without it.
- With no argument inside a project, the wizard asks for the name, then the preset and paths.
  `--json` and `--quiet` cannot ask, so they exit 1.

A member file is `pipelines/NAME/pipeline.yaml` or `pipelines/NAME/pipeline.decoy`, and a name
reaches the same pipeline for either kind. A folder that holds both is refused with
`layout.pipeline_file_ambiguous` (exit 1) by `run NAME`, `run`, `run --all`, `validate NAME` and
`project show`; `project list` reports the project with that code. Remove one file. `decoy init
NAME` exits 1 with the same code when the other kind already exists, and writes nothing.
`decoy convert -o` into such a folder succeeds and warns on stderr that the folder is now ambiguous.
A linked member file is not a member.

`decoy --project DIR init ...` and `DECOY_PROJECT` pick a project without `cd`.

### Outside a project

`init` never turns the folder you stand in into a project. Without `-o` it exits 1 with
`layout.project_not_found` before it reads a file or asks a question. Run `decoy project new .`
first, or write a file of your choice:

```console
$ decoy init data.csv --has-header -o sub/p.yaml    # source written as ../data.csv, target data.masked.csv
$ decoy init data.csv --has-header -o -             # YAML on stdout, nothing written
```

`-o FILE` works anywhere, in or outside a project. The source path is relative to `FILE`'s
folder, so `decoy run sub/p.yaml` finds it. Without a marker above it, the folder of `FILE` acts
as the project root for its outputs (`sub/out/p/<run-id>/`).

## Where a run writes

A relative or bare target path in a pipeline goes to `out/<name>/<run-id>/`. The run summary and
`--json` name the folder. A run that exits 0 moves `LATEST` and `current` to it, unless they already
name a run with a later id. A target that
should land elsewhere has three ways out:

- an absolute path in the YAML, honored as written, for delivery to a fixed place;
- `out/<name>/current/<file>` (or the run id) to read a result back;
- `decoy run --out-dir DIR`, one fixed folder for every output of that run.

A target or quarantine file that is the same file as a file source of the run is refused
(`layout.output_path_is_source`). Give the output another path.

The same code refuses these outputs, before the report or output is written, when they would
replace a protected input. "The pipeline inputs" are:

- the pipeline file
- its file sources
- the snapshot files of its generate columns (`snapshot_file`)
- the key file of a `file:` mask secret (from the YAML or `--mask-secret`)

- `run` and `tokenize`, targets and the quarantine file: the pipeline inputs.
- `unmask --output` and `detokenize --output`: the input file, the vault and the pipeline inputs.
  The default `unmask` name is held to the same rule.
- `report render --output`, and `report show --output` when it writes a report: the evidence file.
- `report integrity` and `report fidelity --output`: both data files, the policy file and the
  pipeline inputs. The default report path in a run folder is held to the same rule.
- `validate compile --output`: the pipeline inputs and the `--profile` file.
- `fit --output`: the source.
- `library export --output`: every existing file except an empty one or an earlier export, which is a
  file that Decoy's export reader accepts whole (`export_destination_unsafe`).
- `ci check --output` and `--unsafe-debug-log`: the manifest, the drift files, the evidence
  manifests and the files those record (not in `--context pre-commit`, which skips that check),
  and the pipeline inputs of each listed pipeline. A symlink as the output is refused first,
  because a `ci check` output must be a regular file.

When the sources of a pipeline cannot be listed (a source path that cannot be resolved), an
existing output is not replaced. Give a new file. `ci check` reports on a pipeline that does not
load and replaces an earlier report as before; it cannot know the sources of that pipeline.

A link, a hard link, `..` and, where the disk ignores letter case, another case name the same file. A new file, or an existing file the command does
not read, is written as before.

### Runs that overlap

Two runs of one pipeline may overlap, for example when a scheduled job starts before the last one
ended. Each delivers to its own run folder and exits 0. `LATEST` and `current` name the run with the
latest id. An id starts with the UTC time at which the run made its folder, after its first checks. So
that is almost always the run that started last, whichever ends first.

When `LATEST` already names a later run at the moment a run delivers, the run is complete, but it is
not the latest. Its summary shows the warning `delivery_pointer_moved`, `--json` lists it in
`warnings`, and the `Latest` line names the other run. The same warning appears when the clock of the
machine moved back after an earlier run. A later run can also deliver just after this one, and then
there is no warning. A script that needs the files of its own run reads them from the `output_dir` that
`decoy run --json` reports, not through `current`. `decoy tokenize` does not report its folder: give each
invocation that can overlap its own `--out-dir`.

- A run waits up to one hour for another run of the pipeline that is delivering at that moment.
- Do not edit `LATEST` to stop a run. Most edits do not: a `LATEST` that was deleted or names an earlier
  run is written again, and one that names a later run is kept. On Linux and macOS a run is refused with
  `delivery_pointer_moved` (exit 3) in two cases, and Decoy runs cause neither. Text that is not a run id
  appeared in `LATEST` after the run opened its delivery, or `LATEST` changed at the moment the run
  replaced it. Text that was there before is replaced, and on Windows it always is.
- Runs that write the same fixed files (`--out-dir`, absolute targets) replace each other's files. A run
  that delivers there while another one does can be refused (exit 3).
- `--vault` and `--evidence-out` name one file, and a run is refused when another one writes it at that
  moment. `decoy run --vault` also refuses a vault that exists, so give runs that can overlap a path
  each. `decoy tokenize --vault` reuses its vault: keep the same path, and do not overlap those runs.
- On Windows there is no lock. Two runs that end at the same instant both deliver, but `LATEST` can
  then name the earlier one.

See `docs/ci-contracts.md` for the evidence manifest paths and `decoy explain` for the exit codes.
