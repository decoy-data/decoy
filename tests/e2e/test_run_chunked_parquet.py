"""`decoy run --chunked` parquet streaming (deferred follow-up 6, 2026-06-12).

Reader and writer are picked by file suffix independently, mirroring the
plain path's free format mixing. Contracts pinned here:

- parquet target: VALUE parity with a plain run for any chunk size
  (each chunk writes one row group, so file bytes are stable only for a
  fixed chunk size); CSV target keeps the original byte-parity contract.
- parquet sources stream via ParquetFile.iter_batches and carry real
  dtypes, the first chunked inputs that are not all-string.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.chunked_fixtures import (
    LATE,
    NESTED_ROWS,
    REFUSED_SOURCES,
    all_null_masked_config,
    calendar_extremes_source,
    empty_required_table,
    far_date_source,
    fixture_f,
    fixture_m,
    frame_with_null_email,
    header_only_csv_config,
    late_source,
    nested_pipeline,
    nested_table,
    three_column_pipeline,
    typed_config,
)

# Keyed strategies need an admitted mask secret (engine 0.17.0); see tests/keyed_secret.py.
pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()


def _read_values(path: Path) -> dict:
    if path.suffix == ".parquet":
        return pq.read_table(str(path)).to_pydict()
    return pa.Table.from_pandas(pd.read_csv(path, dtype=str)).to_pydict()


class TestChunkedParquet:
    def test_parquet_to_parquet_value_parity_with_plain_run(self, tmp_path: Path) -> None:
        cfg = three_column_pipeline(tmp_path, src_fmt="parquet", tgt_fmt="parquet")
        out = tmp_path / "out.parquet"
        assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
        plain = _read_values(out)
        out.unlink()

        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"])
        assert result.exit_code == 0, result.output
        chunked = _read_values(out)
        assert chunked == plain
        assert len(chunked["ssn"]) == 200

    def test_chunk_size_invariance(self, tmp_path: Path) -> None:
        cfg = three_column_pipeline(tmp_path, src_fmt="parquet", tgt_fmt="parquet")
        out = tmp_path / "out.parquet"
        assert (
            runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "7"]).exit_code == 0
        )
        seven = _read_values(out)
        out.unlink()
        assert (
            runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"]).exit_code == 0
        )
        assert _read_values(out) == seven

    def test_same_chunk_size_is_byte_stable(self, tmp_path: Path) -> None:
        cfg = three_column_pipeline(tmp_path, src_fmt="parquet", tgt_fmt="parquet")
        out = tmp_path / "out.parquet"
        assert (
            runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"]).exit_code == 0
        )
        first = out.read_bytes()
        assert (
            runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"]).exit_code == 0
        )
        assert out.read_bytes() == first

    def test_nulls_preserved_through_parquet_stream(self, tmp_path: Path) -> None:
        src = tmp_path / "in.parquet"
        df = frame_with_null_email()
        df.to_parquet(src, index=False)
        cfg = three_column_pipeline(tmp_path, src_fmt="parquet", tgt_fmt="parquet")
        df.to_parquet(src, index=False)  # overwrite the helper's source
        out = tmp_path / "out.parquet"
        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "6"])
        assert result.exit_code == 0, result.output
        values = _read_values(out)
        assert values["email"][3] is None
        assert len(values["email"]) == 20

    def test_csv_source_parquet_target(self, tmp_path: Path) -> None:
        cfg = three_column_pipeline(tmp_path, src_fmt="csv", tgt_fmt="parquet")
        out = tmp_path / "out.parquet"
        assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
        plain = _read_values(out)
        out.unlink()
        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"])
        assert result.exit_code == 0, result.output
        assert _read_values(out) == plain

    def test_parquet_source_csv_target(self, tmp_path: Path) -> None:
        cfg = three_column_pipeline(tmp_path, src_fmt="parquet", tgt_fmt="csv")
        out = tmp_path / "out.csv"
        assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
        plain = _read_values(out)
        out.unlink()
        result = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "33"])
        assert result.exit_code == 0, result.output
        assert _read_values(out) == plain

    def test_empty_parquet_source_writes_valid_zero_row_file(self, tmp_path: Path) -> None:
        cfg = three_column_pipeline(tmp_path, src_fmt="parquet", tgt_fmt="parquet", rows=0)
        out = tmp_path / "out.parquet"
        result = runner.invoke(app, ["run", str(cfg), "--chunked"])
        assert result.exit_code == 0, result.output
        table = pq.read_table(str(out))
        assert table.num_rows == 0
        assert set(table.column_names) == {"ssn", "email", "visits"}


def _row_groups(path: Path) -> list[int]:
    meta = pq.ParquetFile(str(path)).metadata
    return [meta.row_group(i).num_rows for i in range(meta.num_row_groups)]


class TestNestedPassthroughColumns:
    @pytest.mark.parametrize("with_email", [True, False], ids=["F", "F-N"])
    def test_chunked_equals_plain_and_keeps_types(self, tmp_path: Path, with_email: bool) -> None:
        table = nested_table(with_email=with_email)
        cfg = nested_pipeline(tmp_path, table)
        out = tmp_path / "nested_out.parquet"

        plain = runner.invoke(app, ["run", str(cfg)])
        assert plain.exit_code == 0, plain.output
        plain_table = pq.read_table(str(out))
        plain_groups = _row_groups(out)
        out.unlink()

        chunked = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "2"])
        assert chunked.exit_code == 0, chunked.output
        chunked_table = pq.read_table(str(out))

        # Row groups prove --chunk-size 2 took effect, so the last all-null chunk was written.
        assert plain_groups == [3]
        assert _row_groups(out) == [2, 1]
        assert chunked_table.num_rows == 3
        assert chunked_table.equals(plain_table)
        source_schema = pq.read_table(str(tmp_path / "nested_in.parquet")).schema
        assert chunked_table.schema.equals(source_schema)
        for name in ("addr", "tags", "attrs"):
            assert chunked_table.column(name).to_pylist() == table.column(name).to_pylist()
        if with_email:
            leaked = set(NESTED_ROWS["email"]) & set(chunked_table.column("email").to_pylist())
            assert not leaked

    @pytest.mark.parametrize("with_email", [True, False], ids=["F", "F-N"])
    def test_plain_run_keeps_source_schema(self, tmp_path: Path, with_email: bool) -> None:
        table = nested_table(with_email=with_email)
        cfg = nested_pipeline(tmp_path, table)
        result = runner.invoke(app, ["run", str(cfg)])
        assert result.exit_code == 0, result.output
        out = pq.read_table(str(tmp_path / "nested_out.parquet"))
        source_schema = pq.read_table(str(tmp_path / "nested_in.parquet")).schema
        assert out.schema.equals(source_schema)
        assert out.num_rows == 3

    def test_csv_target_refuses_a_nested_column_the_same_way_in_both_modes(
        self, tmp_path: Path
    ) -> None:
        # Main's CSV writer has no text form for struct, list or map (cli_fmt CSV type gate,
        # #397), so a nested column to a CSV target is refused before any write, plain or chunked.
        cfg = nested_pipeline(tmp_path, nested_table(with_email=True), tgt_fmt="csv")
        out = tmp_path / "nested_out.csv"
        plain = runner.invoke(app, ["run", str(cfg)])
        chunked = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "2"])
        for result in (plain, chunked):
            assert result.exit_code == 1, result.output
            assert "column 'addr' has Arrow type struct" in result.output
            assert "which a CSV target cannot write" in result.output
        assert not out.exists()


# ---------------------------------------------------------------------------------------
# PARQUET-CHUNKED-NULLABLE-INT S2: `--chunked` keeps one source type per column. Fixtures F
# (nullable int, uint64, date), M (the type matrix) and R (values pandas refuses) are the
# plan's; goldens live in tests/e2e/fixtures.
# ---------------------------------------------------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures"


def _run_chunked(cfg: Path, size: int = 3, *extra: str):
    return runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", str(size), *extra])


def _out(tmp_path: Path, fmt: str, name: str = "t") -> Path:
    return tmp_path / f"{name}.{fmt}"


def _same_values(got: pa.ChunkedArray, want: pa.ChunkedArray) -> bool:
    """Equal value lists, with NaN equal to NaN."""
    a, b = got.to_pylist(), want.to_pylist()
    return len(a) == len(b) and all(
        x == y or (x != x and y != y)  # NaN is the only value unequal to itself
        for x, y in zip(a, b, strict=True)
    )


def _digests() -> dict[str, str]:
    out = {}
    for line in (FIXTURES / "chunked_parquet_digests.txt").read_text().splitlines():
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip()
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _plain_email(tmp_path: Path, table: pa.Table) -> list:
    """The hashed column of a plain run (tokens, not source values)."""
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    cfg = typed_config(plain_dir, table.select(["email"]))
    assert runner.invoke(app, ["run", str(cfg)]).exit_code == 0
    return pq.read_table(_out(plain_dir, "parquet")).column("email").to_pylist()


class TestChunkedKeepsSourceTypes:
    def test_at_c1_nullable_int_uint64_date_keep_type_and_value(self, tmp_path: Path) -> None:
        src = fixture_f()
        cfg = typed_config(tmp_path, src)
        result = _run_chunked(cfg)
        assert result.exit_code == 0, result.output
        out = pq.read_table(_out(tmp_path, "parquet"))
        assert out.schema.field("n").type == pa.int64()
        assert out.schema.field("u").type == pa.uint64()
        assert out.schema.field("d").type == pa.date32()
        assert out.schema.field("email").type == pa.string()
        for col in ("id", "n", "u", "d"):
            assert out.column(col).to_pylist() == src.column(col).to_pylist()
        assert out.column("email").to_pylist() == _plain_email(tmp_path, src)
        digests = _digests()
        assert digests["pyarrow"] == pa.__version__, "pyarrow moved: update the digest golden"
        assert _sha(_out(tmp_path, "parquet")) == digests["F"]

    def test_at_c2_csv_target_writes_exact_integers(self, tmp_path: Path) -> None:
        cfg = typed_config(tmp_path, fixture_f(), tgt_fmt="csv")
        result = _run_chunked(cfg)
        assert result.exit_code == 0, result.output
        rows = pd.read_csv(_out(tmp_path, "csv"), dtype=str, keep_default_na=False)
        assert rows.loc[3, "n"] == "9007199254740993"
        assert rows.loc[1, "u"] == "9223372036854775813"
        assert rows.loc[2, "u"] == "18446744073709551615"

    def test_at_c3_chunk_size_does_not_change_values_or_types(self, tmp_path: Path) -> None:
        cfg = typed_config(tmp_path, fixture_f())
        seen = []
        for size in (1, 3, 7, 100):
            assert _run_chunked(cfg, size).exit_code == 0
            out = pq.read_table(_out(tmp_path, "parquet"))
            seen.append((out.schema.remove_metadata(), out.to_pydict()))
        assert all(s == seen[0] for s in seen)
        csv_dir = tmp_path / "csv"
        csv_dir.mkdir()
        cfg_csv = typed_config(csv_dir, fixture_f(), tgt_fmt="csv")
        blobs = []
        for size in (1, 3, 7, 100):
            assert _run_chunked(cfg_csv, size).exit_code == 0
            blobs.append(_out(csv_dir, "csv").read_bytes())
        assert len(set(blobs)) == 1

    def test_at_c4_chunk_zero_all_null_in_a_typed_column(self, tmp_path: Path) -> None:
        src = fixture_f().take(list(range(8, -1, -1)))
        cfg = typed_config(tmp_path, src)
        result = _run_chunked(cfg)
        assert result.exit_code == 0, result.output
        out = pq.read_table(_out(tmp_path, "parquet"))
        assert [str(f.type) for f in out.schema] == [
            "int64",
            "int64",
            "uint64",
            "date32[day]",
            "string",
        ]
        for col in ("n", "u", "d"):
            assert out.column(col).to_pylist() == src.column(col).to_pylist()

    def test_at_c8_empty_parquet_keeps_a_required_column(self, tmp_path: Path) -> None:
        cfg = typed_config(tmp_path, empty_required_table())
        result = _run_chunked(cfg)
        assert result.exit_code == 0, result.output
        out = pq.read_table(_out(tmp_path, "parquet"))
        assert out.num_rows == 0
        assert out.schema.field("req").nullable is False
        assert out.schema.field("email").type == pa.string()

    def test_at_c8_empty_csv_source_publishes_its_header(self, tmp_path: Path) -> None:
        """Control (green on base). A header-only CSV source publishes a header-only file; a
        stream that yields no table at all publishes nothing (`test_atomic_output.py`)."""
        path = header_only_csv_config(tmp_path)
        assert runner.invoke(app, ["run", str(path), "--chunked"]).exit_code == 0
        assert (tmp_path / "o.csv").read_bytes() == b'"email"\n'

    def test_at_c8_undeclared_source_column_is_refused_before_any_read(
        self, tmp_path: Path
    ) -> None:
        src = fixture_f()
        cfg = typed_config(tmp_path, src)
        data = yaml.safe_load(cfg.read_text())
        data["tables"][0]["columns"] = [c for c in data["tables"][0]["columns"] if c["name"] != "n"]
        cfg.write_text(yaml.safe_dump(data), encoding="utf-8")
        result = _run_chunked(cfg)
        assert result.exit_code != 0
        assert "undeclared" in result.output
        assert not _out(tmp_path, "parquet").exists()

    def test_at_c9_type_matrix_parquet_target(self, tmp_path: Path) -> None:
        src = fixture_m()
        cfg = typed_config(tmp_path, src)
        result = _run_chunked(cfg)
        assert result.exit_code == 0, result.output
        out_path = _out(tmp_path, "parquet")
        out = pq.read_table(out_path)
        assert (FIXTURES / "chunked_type_matrix.schema.txt").read_text() == (
            out.schema.to_string(show_schema_metadata=True)
        )
        assert _sha(out_path) == _digests()["M"]
        for col in src.column_names:
            if col != "email":
                assert _same_values(out.column(col), src.column(col)), col
        assert out.schema.metadata is None or b"pandas" not in out.schema.metadata
        assert all(not f.metadata for f in out.schema)
        assert out.schema.field("req").nullable is False

    def test_at_c9_golden_matches_output_schema_of_the_source_schema(self) -> None:
        """The golden is the output schema of the source, never regenerated from a run."""
        from decoy_engine import output_schema

        expected = output_schema(fixture_m().schema)
        assert (FIXTURES / "chunked_type_matrix.schema.txt").read_text() == expected.to_string(
            show_schema_metadata=True
        )

    def test_at_c10_type_matrix_csv_target(self, tmp_path: Path) -> None:
        from decoy.cli.io import write_table

        src = fixture_m()
        cfg = typed_config(tmp_path, src, tgt_fmt="csv")
        result = _run_chunked(cfg)
        assert result.exit_code == 0, result.output
        gold_dir = tmp_path / "gold"
        gold_dir.mkdir()
        gold = gold_dir / "gold.csv"
        write_table(src.drop_columns(["email"]), "csv", gold)
        got = pd.read_csv(_out(tmp_path, "csv"), dtype=str, keep_default_na=False)
        want = pd.read_csv(gold, dtype=str, keep_default_na=False)
        for col in want.columns:
            assert got[col].tolist() == want[col].tolist(), col
        assert got.loc[0, "d256"] == "1.25"
        assert got.loc[1, "d256"] == "3.50"
        assert got.loc[2, "u64"] == "18446744073709551615"
        plain = _plain_email(tmp_path, src.select(["email"]))
        assert got["email"].tolist() == [("" if v is None else v) for v in plain]

    def test_at_c17_all_null_masked_chunks_stay_string(self, tmp_path: Path) -> None:
        cfg = all_null_masked_config(tmp_path)
        result = _run_chunked(cfg, 2)
        assert result.exit_code == 0, result.output
        out = pq.read_table(_out(tmp_path, "parquet"))
        assert (FIXTURES / "chunked_all_null_masked.schema.txt").read_text() == (
            out.schema.to_string(show_schema_metadata=True)
        )


# Engine 0.28.6 (7822182c5) names the oracle route's refusal for the time64 value as
# `source_column_unrepresentable`. Source dates outside years 1 to 9999 are a different refusal
# (`source_date_unrepresentable`, engine 0.28.9 #929) and are covered by TestFarDateRefused.
_ORACLE_CODE = {
    "time64_ns": "source_column_unrepresentable",
}


def _config_that_reads_t(tmp_path: Path, table: pa.Table) -> Path:
    """`t` stays as it is, and the rule of another column groups by it. A `when:` cannot read a
    time column: no literal can match one."""
    table = table.append_column("day", pa.array(["2024-01-02"] * len(table)))
    path = typed_config(tmp_path, table)
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    (day,) = [c for c in cfg["tables"][0]["columns"] if c["name"] == "day"]
    options = {"group_by": "t", "date_format": "%Y-%m-%d", "min_days": -9, "max_days": 9}
    day.update(strategy="date_shift", namespace="day_ns", provider_config=options)
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


class TestValuesPandasRefuses:
    @pytest.mark.parametrize("case", sorted(REFUSED_SOURCES))
    def test_at_c12_the_cli_preflight_no_longer_refuses_these_sources(
        self, tmp_path: Path, case: str
    ) -> None:
        """Characterization: engine 0.28.6 profiles these Parquet columns column by column
        (9ab6058b3), so the preflight passes them. The default run publishes the value exactly;
        `--no-native` fails at the run with the coded, value-free refusal, not at preflight."""
        src = REFUSED_SOURCES[case]
        cfg = typed_config(tmp_path, src)
        default = _run_chunked(cfg, 2)
        assert default.exit_code == 0, default.output
        assert pq.read_table(_out(tmp_path, "parquet")).column("t").equals(src.column("t"))
        _out(tmp_path, "parquet").unlink()
        oracle = _run_chunked(cfg, 2, "--no-native")
        assert oracle.exit_code == 3, oracle.output
        assert "source not parsed" not in oracle.output
        assert _ORACLE_CODE[case] in oracle.output
        for marker in ("987654321", "out of range", "nanoseconds", "-1000000"):
            assert marker not in oracle.output, marker
        assert not _out(tmp_path, "parquet").exists()

    @pytest.mark.parametrize("flag", ["--json", "--verbose"])
    @pytest.mark.parametrize("case", sorted(REFUSED_SOURCES))
    def test_at_c12_no_native_fails_coded_and_value_free(
        self, tmp_path: Path, case: str, flag: str
    ) -> None:
        # The oracle leg's raw pandas or pyarrow error is replaced by a coded, value-free one (the
        # raw text quotes the cell); neither the output nor the run handler's seam holds a value.
        cfg = typed_config(tmp_path, REFUSED_SOURCES[case])
        result = _run_chunked(cfg, 2, "--no-native", flag)
        assert result.exit_code == 3, result.output
        assert _ORACLE_CODE[case] in result.output
        for marker in ("987654321", "out of range", "nanoseconds", "-1000000"):
            assert marker not in result.output, marker
        assert not _out(tmp_path, "parquet").exists()

    @pytest.mark.parametrize("flag", ["--json", "--verbose"])
    @pytest.mark.parametrize("case", sorted(REFUSED_SOURCES))
    def test_at_c14_a_read_refused_value_is_coded_and_value_free(
        self, tmp_path: Path, case: str, flag: str
    ) -> None:
        cfg = _config_that_reads_t(tmp_path, REFUSED_SOURCES[case])
        result = _run_chunked(cfg, 2, flag)
        assert result.exit_code == 3, result.output
        assert "chunked_passthrough_value_unrepresentable" in result.output
        for marker in ("987654321", "out of range", "nanoseconds", "-1000000"):
            assert marker not in result.output, marker
        assert not _out(tmp_path, "parquet").exists()


def _late_run(tmp_path: Path, case: str, *flags: str, read: bool = False):
    config = _config_that_reads_t if read else typed_config
    cfg = config(tmp_path, late_source(case))
    return _run_chunked(cfg, 20_000, *flags)


@pytest.mark.parametrize("case", sorted(LATE))
class TestLateRefusedValue:
    def test_default_run_publishes_the_value_exactly(self, tmp_path: Path, case: str) -> None:
        result = _late_run(tmp_path, case)
        assert result.exit_code == 0, result.output
        out = pq.read_table(_out(tmp_path, "parquet"))
        assert out.column("t").equals(late_source(case).column("t"))

    @pytest.mark.parametrize("flags", [("--json",), ("--verbose",)])
    def test_a_read_column_is_coded_and_value_free(
        self, tmp_path: Path, case: str, flags: tuple[str, ...]
    ) -> None:
        result = _late_run(tmp_path, case, *flags, read=True)
        assert result.exit_code == 3, result.output
        assert "chunked_passthrough_value_unrepresentable" in result.output
        for marker in LATE[case][2]:
            assert marker not in result.output, marker
        assert not _out(tmp_path, "parquet").exists()

    @pytest.mark.parametrize("flags", [("--json",), ("--verbose",)])
    def test_no_native_is_coded_and_value_free(
        self, tmp_path: Path, case: str, flags: tuple[str, ...]
    ) -> None:
        result = _late_run(tmp_path, case, "--no-native", *flags)
        assert result.exit_code == 3, result.output
        # The bad value is in a later chunk, so the oracle route refuses it as the full-frame
        # code (engine 0.28.6, 7822182c5).
        assert "full_frame_value_unrepresentable" in result.output
        for marker in LATE[case][2]:
            assert marker not in result.output, marker
        assert not _out(tmp_path, "parquet").exists()


_FAR_DATE_NUMBER = re.compile(r"(?<![\w.])(?:-?1000000|-?0?768)(?![\w.])")


def _places_for_a_value(output: str, tmp_path: Path) -> list[str]:
    """The text a source value could stand in: the string values of a `--json` document, else the
    whole output. Folder names, numbers such as timings, and digits inside an id are not places."""
    try:
        document = json.loads(output)
    except ValueError:
        return [output.replace(str(tmp_path), "")]
    found: list[str] = []
    pending = [document]
    while pending:
        node = pending.pop()
        if isinstance(node, str):
            found.append(node.replace(str(tmp_path), ""))
        elif isinstance(node, (dict, list)):
            pending.extend(node.values() if isinstance(node, dict) else node)
    return found


_FAR_DATE_MESSAGE = (
    "The source date column holds a date outside the supported calendar range, outside the"
    " nanosecond range, or in an unknown time zone."
)


class TestFarDateRefused:
    def test_the_calendar_extremes_publish_exactly(self, tmp_path: Path) -> None:
        src = calendar_extremes_source()
        result = _run_chunked(typed_config(tmp_path, src), 2)
        assert result.exit_code == 0, result.output
        assert pq.read_table(_out(tmp_path, "parquet")).column("t").equals(src.column("t"))

    def test_the_check_finds_a_value_and_passes_over_ids_and_timings(self, tmp_path: Path) -> None:
        def found(output: str) -> bool:
            texts = _places_for_a_value(output, tmp_path)
            return any(_FAR_DATE_NUMBER.search(text) for text in texts)

        for leak in ("bad year -768", '{"error": "got 1000000"}', '{"a": ["-0768-01-01"]}'):
            assert found(leak), leak
        clean = '{"s": 5.768, "n": 768, "id": "a768f", "p": "run-595768", "t": "T1.768Z"}'
        assert not found(clean), clean

    @pytest.mark.parametrize(
        ("flags", "when"),
        [
            ((), False),
            (("--no-native",), False),
            (("--no-native", "--verbose"), False),
            (("--json",), True),
            (("--verbose",), True),
        ],
        ids=["default", "no-native", "no-native-verbose", "when-json", "when-verbose"],
    )
    def test_a_date_before_year_1_is_refused_with_a_coded_value_free_error(
        self, tmp_path: Path, flags: tuple[str, ...], when: bool
    ) -> None:
        when_map = {"email": "t != '2020-01-01'"} if when else None
        cfg = typed_config(tmp_path, far_date_source(), when=when_map)
        result = _run_chunked(cfg, 20_000, *flags)
        assert result.exit_code == 3, result.output
        assert "source_date_unrepresentable" in result.output
        # The whole diagnostic is the fixed engine sentence, so no spelling of the date can leak.
        assert _FAR_DATE_MESSAGE in " ".join(result.output.split())
        if "--json" in flags:
            # Only the JSON result names the table; the text message does not name table or column.
            assert '"name": "t"' in result.output
        for marker in ("year -768", "out of range"):
            assert marker not in result.output, marker
        for text in _places_for_a_value(result.output, tmp_path):
            assert not _FAR_DATE_NUMBER.search(text), text
        assert not _out(tmp_path, "parquet").exists()
