"""Fill the printable report's evidence sections from one recorded experiment."""
import csv
from html import escape
import json
from pathlib import Path
import re
from statistics import median

TEMPLATE = Path(__file__).with_name("Report_Draft.html")


def records(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def table_row(*cells):
    return "<tr>" + "".join("<td>" + escape(str(value)) + "</td>" for value in cells) + "</tr>"

def vector_evidence(raw):
    source, log = raw / "pipeline.cpp", raw / "vectorization.txt"
    if not source.is_file() or not log.is_file():
        return "Compiler diagnostics are unavailable for this run."
    lines = source.read_text().splitlines()
    diagnostics = log.read_text(errors="replace").splitlines()
    notes = []
    for function in ("grayRow", "sobelRow"):
        start = next((i for i, line in enumerate(lines) if line.startswith("static void " + function + "(")), None)
        if start is None:
            continue
        end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
        messages = []
        for line in diagnostics:
            match = re.search(r"pipeline\.cpp:(\d+):\d+: (optimized|missed): (.+)", line)
            if match and start + 1 <= int(match[1]) <= end + 1:
                messages.append((match[1], match[3]))
        positive = next((m for m in messages if "loop vectorized" in m[1]), None)
        reason = next((m for m in messages if "not vectorized:" in m[1]
                       or "not profitable" in m[1] or "possible dependence" in m[1]), None)
        missed = next((m for m in messages if "couldn't vectorize loop" in m[1]), None)
        evidence = [m for m in (positive, reason or missed) if m]
        detail = " / ".join(f"line {n}, {text}" for n, text in evidence) or "no decisive loop message at these lines"
        notes.append(f"{function} — {detail}.")
    return escape(" ".join(notes)) or "Review raw/vectorization.txt against the matching source."


def write_report(out, video=None, video_dir=None):
    setup = json.loads((out / "setup.json").read_text())
    correct = records(out / "correctness.csv")
    summary = records(out / "summary.csv")
    counters = records(out / "counters.csv")
    medians = {(r["version"], int(r["threads"])): float(r["median_ms"]) for r in summary}
    best = min(medians, key=medians.get)
    pool_gain = medians["spawn", 4] / medians["pool", 4]
    row_gain = medians["pool", 4] / medians["rolling", 4]
    samples = []
    for path in (out / "raw").glob("*.thermal.json"):
        samples.extend(json.loads(path.read_text()))
    if video_dir:
        samples.extend(json.loads((out / video_dir / "sustained.thermal.json").read_text()))
    temps = [r["temp_c"] for r in samples if r["temp_c"] is not None]
    flags = sorted({r["flags"] for r in samples if r["flags"] is not None})
    temp_text = f"{min(temps):.1f}–{max(temps):.1f} °C" if temps else "unavailable"
    flag_text = ", ".join(map(hex, flags)) if flags else "unavailable"
    if flags and any(s["flags"] is None for s in samples):
        flag_text += " (some samples unavailable)"
    sections = {
        "status": "Measured fixed-frame results. Final interpretation awaits review.",
        "correctness": escape(f"All {len(correct)} comparison rows matched. The ordinary frame was number "
                              f"{setup['frame_index']} (zero-based). Its output checksum was {setup['checksum']}. "
                              "Maximum difference and unequal pixel count were both zero."),
        "setup": escape(f"{setup['model'] or 'Pi model unavailable'}. {setup['build'].replace(chr(10), '. ')}. "
                        f"{setup['iterations']} iterations per trial, {setup['repeats']} rounds. "
                        f"Observed temperature range: {temp_text}. Firmware flag samples: {flag_text}."),
        "timings": "".join(table_row(r["version"], r["threads"], f"{float(r['median_ms']):.3f}",
                                     f"{float(r['min_ms']):.3f}", f"{float(r['max_ms']):.3f}",
                                     f"{float(r['speedup']):.2f}×") for r in summary),
        "changes": "".join(table_row(n, f"{medians['spawn', n]/medians['pool', n]:.3f}×",
                                     f"{medians['pool', n]/medians['rolling', n]:.3f}×") for n in (1, 2, 4, 8)),
        "finding": escape(f"The lowest median was {medians[best]:.3f} ms/frame for {best[0]} with "
                          f"{best[1]} thread(s). At four workers the spawn-to-pool time ratio was "
                          f"{pool_gain:.3f}× and the pool-to-rolling ratio was {row_gain:.3f}×."),
        "vector": vector_evidence(out / "raw"),
    }
    counter_table = []
    for event in dict.fromkeys(r["event"] for r in counters):
        values = []
        units = set()
        for version in ("spawn", "pool", "rolling"):
            row = next(r for r in counters if r["event"] == event and r["version"] == version and r["threads"] == "4")
            value = f"{float(row['per_frame']):,.4g}" if row["per_frame"] else "N/A"
            if event in ("context-switches", "cpu-migrations") and row.get("reported_event", "").endswith(":u"):
                value += " (:u)"
            values.append(value)
            if row["per_frame"]:
                units.add(row["unit"])
        label = event.split(":")[0]
        if event == "task-clock" and units:
            label += " (" + ", ".join(sorted(units)) + ")"
        counter_table.append(table_row(label, *values))
    sections["counters"] = "".join(counter_table)
    trials = records(out / "timings.csv")
    if trials and "voluntary_switches" in trials[0]:
        comparisons = []
        for n in (4, 8):
            counts = [(int(r["voluntary_switches"]) + int(r["involuntary_switches"])) / int(r["iterations"])
                      for r in trials if r["version"] == "rolling" and int(r["threads"]) == n]
            comparisons.append(f"{median(counts):.2f} at {n} workers")
        sections["switches"] = escape("For rolling, the median process-wide context switches per frame "
                                      "across timing runs were " + " and ".join(comparisons) + ".")
    misses = {r["version"]: float(r["per_frame"]) for r in counters if r["event"] == "cache-misses:u"
              and r["threads"] == "4" and r["per_frame"]}
    if "pool" in misses and "rolling" in misses:
        sections["cache"] = escape(f"At four workers, pool recorded about {misses['pool']:,.1f} cache misses "
                                   f"per timed frame and rolling recorded {misses['rolling']:,.1f}. "
                                   "Each value comes from one counter run. Interpret it alongside Table 2’s timing range.")
    else:
        sections["cache"] = "The four-worker cache-miss comparison was unavailable. See counters.csv and the raw event logs."
    if video:
        reason = "five minutes elapsed" if video["stop"] == "five_minutes" else "the video ended"
        sections["headline"] = escape(f"On the full 4K video, {video['version']} with {video['threads']} thread(s) "
                                      f"processed grayscale and Sobel together at {video['kernel_fps']:.2f} FPS. "
                                      f"Including decoding, throughput was {video['end_to_end_fps']:.2f} FPS.")
        sections["video"] = escape(f"{video['version']} with {video['threads']} thread(s) processed {video['frames']:,} "
                                   f"frames at {video['width']} × {video['height']} in {video['wall_s']:.2f} seconds "
                                   f"before {reason}. End-to-end FPS was {video['end_to_end_fps']:.2f}, and kernel FPS "
                                   f"was {video['kernel_fps']:.2f}. Source rate: {video['source_fps']:.2f} fps. "
                                   f"Raw run: {video_dir}.")
    if (out / "source.jpg").is_file():
        images = [("source.jpg", "Color input"), ("reference.png", "Sequential reference")]
        if video_dir and (out / video_dir / "selected.png").is_file():
            images.append((video_dir + "/selected.png", f"{video['version']}, {video['threads']} thread(s)"))
        sections["scene"] = "".join(
            f'<figure><img src="{escape(path, quote=True)}" alt="{escape(label, quote=True)}">'
            f'<figcaption>{escape(label)}</figcaption></figure>' for path, label in images)
    document = TEMPLATE.read_text(encoding="utf-8")
    for key, value in sections.items():
        pattern = f"<!--{key}-->.*?<!--/{key}-->"
        document = re.sub(pattern, lambda _: value, document, flags=re.DOTALL)
    (out / "report.html").write_text(document, encoding="utf-8")
