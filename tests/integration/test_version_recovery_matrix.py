import csv
import subprocess
import sys
from pathlib import Path


def test_version_recovery_matrix(tmp_path):
    root = Path(__file__).resolve().parents[2]
    output = tmp_path / "matrix"
    subprocess.run(
        [sys.executable, root / "scripts/run_version_recovery.py", "--output", output], check=True
    )
    with (output / "measurements.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 9
    assert {row["fault_id"] for row in rows} == {"attempt-0:planner"}
    selected = [row for row in rows if row["method"] == "selective_recovery"]
    assert [r["condition"] for r in selected] == ["unchanged", "price_change", "unrelated_order"]
    assert [r["orders"] for r in selected] == ["[330]", "[350]", "[330]"]
    assert [r["valid_reused"] for r in selected] == ["1", "0", "1"]
    assert [r["mismatches"] for r in selected] == ["0", "1", "0"]
    assert all(r["correct"] == "True" for r in selected)
    assert all(r["other_preserved"] == "True" for r in rows if r["condition"] == "unrelated_order")
