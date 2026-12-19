"""scripts/benchmark.py at a small size: it runs end to end and prints both timings."""

import importlib.util
import re
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "benchmark.py"


def test_benchmark_prints_both_timings(capsys):
    spec = importlib.util.spec_from_file_location("benchmark", SCRIPT)
    benchmark = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)

    assert benchmark.main(pages=(10, 6, 4), dim=8, queries=5) == 0
    out = capsys.readouterr().out
    chunks = int(re.search(r"(\d+) chunks", out).group(1))
    assert 50 <= chunks <= 70
    assert re.search(r"ready to answer: \d+\.\d\d s in process, \d+\.\d\d s from a cold start", out)
    assert re.search(r"search: median \d+ ms, slowest \d+ ms \(target 200 ms", out)
