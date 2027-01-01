"""Summarize a passive input trace without printing individual records."""
import argparse
from collections import Counter
import json
from pathlib import Path


START = {"alt": "released", "mouse4": "copy", "mouse5": "copy", "ctrl_c": "manual"}


def summarize(lines):
    starts = Counter()
    delays = {key: [] for key in START}
    failures = Counter()
    price = []
    requests = 0
    gaps = 0
    for line in lines:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            gaps += 1
            continue
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("source", "command", "result")):
            gaps += 1
            continue
        command, result = row["command"], row["result"]
        if result == "gap":
            gaps += 1
        if row["source"] == "x11" and command == "alt" and result == "released":
            starts[command] += 1
        if row["source"] == "service" and command == "copy" and result in (
                "busy", "not_ready", "expired", "not_confirmed", "invalid_result", "cancelled", "target_changed"):
            failures["service_" + result] += 1
        if row["source"] == "exchange" and command == "ctrl_d":
            if result in ("shortcut", "file"):
                requests += 1
            elif result == "sent":
                ms = row.get("delay_ms")
                if type(ms) is int and 0 <= ms <= 65535:
                    price.append(ms)
                else:
                    gaps += 1
        if row["source"] != "wine":
            continue
        if command == "copy" and result in ("busy", "timeout", "expired", "target_changed",
                                            "clipboard_changed", "focus_lost"):
            failures[result] += 1
        if command not in START:
            continue
        if result == START[command]:
            starts[command] += 1
        if result == "frame_ready":
            ms = row.get("delay_ms")
            if type(ms) is int and 0 <= ms <= 65535:
                delays[command].append(ms)
            else:
                gaps += 1

    def duration(values):
        # Nearest rank. A small sample has a p95 close to its maximum.
        values.sort()
        return f"{values[(95 * len(values) - 1) // 100]} ms" if values else "n/a"

    for command, values in delays.items():
        if starts[command] or values:
            yield f"{command}  starts={starts[command]}  frames={len(values)}  p95={duration(values)}"
    if requests or price:
        yield f"ctrl_d  starts={requests}  replies={len(price)}  p95={duration(price)}"
    for reason, count in sorted(failures.items()):
        yield f"copy  {reason}={count}"
    yield f"gaps={gaps}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    with parser.parse_args().trace.open("rb") as trace:
        print(*summarize(trace), sep="\n")
