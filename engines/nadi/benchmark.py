#!/usr/bin/env python3
"""Compare local JSONL health round-trips with a Python stdlib baseline."""

import json
import statistics
import subprocess
import sys
import time


def percentile(samples, p):
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * p))]


def run_go(binary, count):
    proc = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, bufsize=1)
    samples = []
    try:
        for i in range(count):
            request = {"version": 1, "id": f"b{i}", "type": "health"}
            start = time.perf_counter_ns()
            proc.stdin.write(json.dumps(request, separators=(",", ":")) + "\n")
            proc.stdin.flush()
            response = json.loads(proc.stdout.readline())
            samples.append(time.perf_counter_ns() - start)
            if response.get("status") != "ok" or response.get("id") != f"b{i}":
                raise RuntimeError(f"invalid Go response: {response!r}")
        proc.stdin.write('{"version":1,"id":"stop","type":"shutdown"}\n')
        proc.stdin.flush()
        proc.stdout.readline()
        proc.wait(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return samples


def run_python(count):
    samples = []
    for i in range(count):
        request = {"version": 1, "id": f"b{i}", "type": "health"}
        start = time.perf_counter_ns()
        encoded = json.dumps(request, separators=(",", ":"))
        decoded = json.loads(encoded)
        response = {"version": 1, "id": decoded["id"], "status": "ok",
                    "payload": {"status": "ok", "supervisor": {"closed": False, "workers": 0}}}
        json.loads(json.dumps(response, separators=(",", ":")))
        samples.append(time.perf_counter_ns() - start)
    return samples


def report(name, samples):
    print(json.dumps({"case": name, "n": len(samples), "p50_ns": int(statistics.median(samples)),
                      "p95_ns": percentile(samples, .95), "p99_ns": percentile(samples, .99)},
                     sort_keys=True))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: python3 benchmark.py NADI_BINARY REQUEST_COUNT")
    binary, count_text = sys.argv[1:]
    count = int(count_text)
    if not 1 <= count <= 1_000_000:
        raise SystemExit("REQUEST_COUNT must be 1..1000000")
    report("python_jsonl_baseline", run_python(count))
    report("go_stdio_supervisor", run_go(binary, count))
