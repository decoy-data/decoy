# Trace export to your collector

Status: current

`decoy run` can send OpenTelemetry traces of a run to an OTLP/HTTP collector you operate.
Export is off unless you ask for it. This page lists what leaves the machine and the limits
you should know before you turn it on.

## Turn it on

The signed bundle already includes the extra. On a pip or source install, add it first, then name
the collector:

```
pip install decoy-cli[otel]
decoy run pipeline.yaml --otel-endpoint https://collector.example/v1/traces
```

`DECOY_OTEL_ENDPOINT` does the same without the flag. If the extra is missing, the flag exits
1 with `missing_extra`; the variable alone prints one warning and the run continues without
traces. Credentials go in `DECOY_OTEL_HEADERS` as `name=value,name=value`. There is no
headers flag, so a token never shows in the process list. Headers need an `https://`
endpoint, except for a loopback host (`localhost`, `127.0.0.0/8`, `::1`). A URL with
credentials, a query string or a fragment is refused with exit 1; the message names the
setting, never its value.

## What is exported

One trace per run. The root span is `decoy.run`. Under it sit the engine's phase spans, named
`decoy.phase.<phase>` (resolve, mask, publish and the other engine phases).

Span names, attribute keys and string values come from closed sets:

| Attribute | Value |
|---|---|
| `decoy.phase` | an engine phase name |
| `decoy.rows_in`, `decoy.rows_out`, `decoy.bytes` | counts |
| `decoy.elapsed_s` | seconds |
| `decoy.reason` | a registered reason code |
| `error.type` | an engine error class name, a builtin exception name, or the fallback `Exception`; only on a failed span |
| `decoy.outcome` | `success` or `failed` (root span) |
| `decoy.spans_dropped` | spans the run produced past the 256 cap (root span) |
| `decoy.engine.version` | the engine version (root span) |

A failed `decoy.run` span carries the reason of the run in `decoy.reason`, as
`namespace.code`. A code that the engine registry does not hold reads
`decoy.unregistered_reason`.

`decoy.outcome` is the status of the run when it ends: `success` for exit 0 and 4 (findings),
`failed` for every other end, a stop included. The process can exit differently if stdout is
lost afterwards, or a stop arrives while the trace is sent or is reported after the span
closed. A notification (`--notify`) describes the end of the pipeline: if stdout cannot be
written afterwards, the process can still exit 3. A stop after the outputs are in place gives a
failed span, with a `decoy.reason` only where the run had already failed, and the message of a run that was stopped early is sent
after its span has closed.

The resource carries `service.name=decoy-cli` and the CLI version. Nothing else is sent: no
table, column or file name, no path, no connection string, no cell value, no error text. A
failed span has status ERROR with no description and no exception event.

## Standard `OTEL_*` variables are ignored

`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS`, `OTEL_RESOURCE_ATTRIBUTES`,
certificate, compression and proxy variables have no effect. Only the Decoy settings above
choose the endpoint and the headers, so an organisation-wide token meant for another
collector is never sent to this one. Redirects are not followed, and only a 2xx reply counts
as delivered.

## Limits

- **Differential-privacy fits.** A DP fit (`decoy fit --epsilon`) checks the platform first, for
  both the signed bundle and a source install of `decoy-cli[otel]`. The platform is certified only
  on Linux x86-64 with glibc and CPython. On `linux-aarch64` and `macos-arm64`, and on any other
  host such as a musl or non-CPython source install, it refuses with `dp_platform_uncertified`. On a
  certified platform the stack check runs next: the `otel` extra adds five packages (the
  OpenTelemetry API, SDK, semantic conventions, proto and OTLP common packages), the engine
  fingerprints every installed package, and only the exact certified set passes, so the fit refuses
  with `dp_stack_uncertified`. The `linux-x86_64` bundle stops there. No install is
  certified today, so a DP fit refuses with or without the extra.
- **A dead collector loses spans, silently.** Export runs on a background thread with one
  attempt per batch and no retry. If the collector is down, slow or refuses the data, the
  spans are dropped, nothing is logged, and the run still passes. The exit code, the `--json`
  envelope and stderr do not change.
- **Exit can wait up to 2 seconds.** At the end of the run the CLI flushes for at most 2
  seconds, then exits. Spans still queued after that are lost.
- **Worker threads.** Engine worker threads report to no recorder, so their phases are
  missing. The `--chunked` route (`run_mask_pipeline_chunked`), the `--rows` preview and the
  generate paths all export engine phase spans under the `decoy.run` root span.
- **Trust.** Self-signed or internal-CA collectors are not supported: the exporter uses the
  CA list bundled with its HTTP client (certifi) and accepts no custom CA file. Credential
  headers need `https`.
