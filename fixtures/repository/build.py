from pathlib import Path

source = Path(__file__).resolve().parent / "src/calculator.py"
target = source.parents[1] / "artifacts/calculator.txt"
target.parent.mkdir(exist_ok=True)
target.write_bytes(source.read_bytes())
