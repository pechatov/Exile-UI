"""Compare two per-frame CSV recordings of the same Atlas drag."""
import argparse
import csv
import math
from pathlib import Path


def p99(lines):
    rows = csv.reader(lines)
    for row in rows:
        keys = [name.strip().lower() for name in row]
        column = next((i for i, key in enumerate(keys) if key in {"frametime", "frametime_ms"}), None)
        if column is not None:
            break
    else:
        raise ValueError("missing frametime_ms column")
    values = []
    for row in rows:
        if not row:
            continue
        try:
            value = float(row[column])
        except (ValueError, IndexError):
            raise ValueError("invalid frame duration") from None
        if not math.isfinite(value) or value <= 0:
            raise ValueError("invalid frame duration")
        values.append(value)
    if len(values) < 100:
        raise ValueError("need at least 100 frames per recording")
    values.sort()
    return len(values), values[(99 * len(values) - 1) // 100]


def comparison(before, after, before_hz, after_hz):
    if before_hz != after_hz or before_hz <= 0:
        raise ValueError("use the same positive mouse polling rate for both recordings")
    n, base = p99(before)
    m, current = p99(after)
    return (f"mouse={before_hz} Hz  baseline={n} frames  p99={base:.3f} ms\n"
            f"candidate={m} frames  p99={current:.3f} ms  change={current - base:+.3f} ms "
            f"({100 * (current / base - 1):+.1f}%)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--mouse-hz", type=int, required=True, nargs=2, metavar=("BASE", "NEW"))
    args = parser.parse_args()
    try:
        with (args.baseline.open(encoding="utf-8-sig", newline="") as before,
              args.candidate.open(encoding="utf-8-sig", newline="") as after):
            print(comparison(before, after, *args.mouse_hz))
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
