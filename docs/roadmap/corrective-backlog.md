# Corrective backlog

Status: current

Part of the roadmap: [ROADMAP.md](../ROADMAP.md). Added to the repo on 2026-12-11 (decided 2026-12-11: the corrective list must live in the repo as retained future work). The order to work it in is in [future-work.md](future-work.md). New capability is in [feature-backlog.md](feature-backlog.md); `FB-nnn` ids in the area files point to items there.

This list holds findings that did not block V1: bugs, gaps, leaks, weak tests, cleanup and wrong docs. It is corrective only. Duplicates are merged. Most items land after 0.1.0. The exception is the pre-freeze breaking changes (decided 2026-12-11, see [future-work.md](future-work.md)): entries tagged `[bucket: 0.1.0, before the freeze]` land before the 1.0 freeze.

The list is split into one file per area, in the folder [corrective/](corrective/). Each file starts with a Themes block, then its items.

Item format: `- [KEY, YYYY-MM-DD] <defect>. <fix if known>. (<file:line>)`. Every item has this one shape. The key is the row or slice key, `NO-ROW` when the item belongs to no row, and the date is `undated` when it is not known. The text says what is wrong and, when known, the fix and the place in the code. It does not say how or when the item was found. The order of items within an area has no meaning. A bracket tag such as `[bucket: 1.x patch]` may end an item. It is the old backlog bucket: 1.x patch or minor, 2.0, or "either" when the answer depends on how the fix is built.

Themes: each area file starts with a short Themes block. A theme groups the items of the area that one design change can close. It gives a rough item count (from keyword matching), importance (H, M, L), size (S under 2 days, M up to a week, L up to 3 weeks, XL larger) and the recommended fix. A theme that ends with "Placed 2026-12-11" has a release; the themes with no release are grouped in [releases-1x/section-5.md](releases-1x/section-5.md). An item that ends with `(likely fixed)` looked fixed on the default branch on 2026-12-11 in a quick check; confirm before you close it.

## How to add an item

1. Pick the area file in the table below.
2. Add one line in the item format above at the end of that file's items. The order of items has no meaning, so appending is fine.
3. Update the item count in the table.
4. Send it through a docs PR. Do not use a separate inbox file.

## Areas

Items: 1069.

| Area | File | Items |
|---|---|---|
| Engine native and Rust routes | [corrective/engine-native.md](corrective/engine-native.md) | 95 |
| Engine masking, faker and keys | [corrective/engine-masking.md](corrective/engine-masking.md) | 149 |
| Generation and fit | [corrective/generation.md](corrective/generation.md) | 67 |
| Leak safety and error text | [corrective/leak.md](corrective/leak.md) | 81 |
| CLI and .decoy language | [corrective/cli-language.md](corrective/cli-language.md) | 122 |
| Init and scan | [corrective/init.md](corrective/init.md) | 63 |
| File access, scratch and delivery | [corrective/file-access.md](corrective/file-access.md) | 120 |
| Platform (API, jobs, scheduler) | [corrective/platform.md](corrective/platform.md) | 48 |
| Release, packaging and signing | [corrective/release.md](corrective/release.md) | 34 |
| Tests, sentries and CI | [corrective/tests.md](corrective/tests.md) | 154 |
| Docs and wording | [corrective/docs.md](corrective/docs.md) | 54 |
| Performance | [corrective/performance.md](corrective/performance.md) | 13 |
| Other | [corrective/other.md](corrective/other.md) | 48 |
| V1 records (kept for the record, not V2 work) | [corrective/v1-records.md](corrective/v1-records.md) | 21 |
