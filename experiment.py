"""Pi experiment driver. Each run keeps its commands, raw output and input identity."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import shlex
import shutil
import statistics
import subprocess
import sys
import time

from reporting import write_report

ROOT = Path(__file__).resolve().parent
BIN = ROOT / "sobel"
CONFIGS = [("reference", 1)] + [(version, n) for version in ("spawn", "pool", "rolling")
                               for n in (1, 2, 4, 8)]
EVENTS = ("cycles:u", "instructions:u", "cache-references:u", "cache-misses:u", "task-clock",
          "context-switches", "cpu-migrations", "page-faults")
ENV = dict(os.environ, LC_ALL="C")


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def read_text(path):
    try:
        return Path(path).read_text().strip("\x00\n ")
    except OSError:
        return None


def thermal():
    flags = None
    if shutil.which("vcgencmd"):
        proc = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, env=ENV)
        if proc.returncode == 0 and proc.stdout.strip().startswith("throttled=0x"):
            flags = int(proc.stdout.strip().split("=")[1], 16)
    raw = read_text("/sys/class/thermal/thermal_zone0/temp")
    return {"unix_s": time.time(), "temp_c": int(raw) / 1000 if raw else None, "flags": flags}


def limit_seen(samples):
    flags = [s["flags"] for s in samples if s["flags"] is not None]
    return bool(flags and (any(f & 0xf for f in flags) or (flags[-1] & ~flags[0] & 0xf0000)))


def cool_before(raw, name, target):
    samples = [thermal()]
    while samples[-1]["temp_c"] is not None and samples[-1]["temp_c"] > target:
        if time.time() - samples[0]["unix_s"] > 600:
            raise RuntimeError(f"Pi did not cool to {target} C before {name}")
        time.sleep(6)
        samples.append(thermal())
    save_json(raw / (name + ".cooling.json"), samples)


def run(raw, name, args, monitor=False, sustained=False):
    """Write stdout and stderr even on failure. Log thermal flags outside the kernel."""
    args = list(map(str, args))
    (raw / (name + ".cmd")).write_text(shlex.join(args) + "\n")
    samples = [thermal()] if monitor else []
    with (raw / (name + ".out")).open("w") as out, (raw / (name + ".err")).open("w") as err:
        with subprocess.Popen(args, stdout=out, stderr=err, env=ENV) as proc:
            while True:
                try:
                    status = proc.wait(timeout=10 if monitor else None)
                    break
                except subprocess.TimeoutExpired:
                    samples.append(thermal())
    if monitor:
        samples.append(thermal())
        save_json(raw / (name + ".thermal.json"), samples)
        if not sustained and limit_seen(samples):
            raise RuntimeError(f"Power/thermal limit during {name}. Inspect the saved thermal log before repeating.")
    return status


def checked(raw, name, args, monitor=False, sustained=False):
    if run(raw, name, args, monitor, sustained):
        raise RuntimeError(f"{name} failed. See {raw / (name + '.err')}")
    return (raw / (name + ".out")).read_text()


def bench_args(config, frame, count):
    return [BIN, "bench", *config, frame, count]


def validated_output(text, config, iterations, expected, min_seconds=2):
    row = json.loads(text)
    if ((row["version"], row["threads"]) != config or row["iterations"] != iterations
            or row["checksum"] != expected or row["height"] != 2160 or row["width"] not in (3840, 4096)):
        raise RuntimeError(f"Configuration, size or checksum changed during {config}")
    if row["kernel_s"] <= 0 or row["kernel_s"] < min_seconds:
        raise RuntimeError("Measured loop too short. Increase --iterations and use a fresh results folder.")
    return row


def profile(raw, frame, iterations, expected, resume=False):
    perf = shutil.which("perf")
    rows = []
    if perf and (not resume or not (raw / "perf_version.out").is_file()) and run(raw, "perf_version", [perf, "--version"]):
        perf = None
    for config in CONFIGS:
        for event in EVENTS:
            name = f"perf_{config[0]}_{config[1]}_{event.split(':')[0]}"
            value, unit, reported_event = None, "", ""
            status = "perf unavailable"
            if perf:
                command = [perf, "stat", "-x", ";", "--no-big-num", "-e", event, "--",
                           *bench_args(config, frame, iterations)]
                base_name = name
                rc = None
                if resume:
                    # Preserve all older attempts. Reuse only complete, matching runs with a valid counter.
                    attempt = 0
                    while (raw / (name + ".cmd")).exists():
                        saved = [raw / (name + suffix) for suffix in (".cmd",".out",".err",".thermal.json")]
                        if all(p.is_file() for p in saved) and saved[0].read_text().strip() == shlex.join(list(map(str,command))):
                            samples = json.loads(saved[3].read_text())
                            values = [line.split(";") for line in saved[2].read_text().splitlines()]
                            if (saved[1].stat().st_size and len(samples) >= 2 and not limit_seen(samples)
                                    and any(len(f) >= 3 and f[2].split(":")[0] == event.split(":")[0] for f in values)):
                                validated_output(saved[1].read_text(), config, iterations, expected)
                                rc = 0
                                break
                        attempt += 1
                        name = f"{base_name}_retry{attempt}"
                    if rc is None:
                        cool_before(raw, name, 65)
                if rc is None:
                    rc = run(raw, name, command, monitor=True)
                stdout = (raw / (name + ".out")).read_text()
                stderr = (raw / (name + ".err")).read_text()
                if stdout.strip():
                    validated_output(stdout, config, iterations, expected)
                elif not rc:
                    raise RuntimeError(f"Missing benchmark output in {name}")
                if rc:
                    # Treat known counter/permission errors as missing evidence. Surface other failures.
                    unavailable = ("permission", "not supported", "unknown event", "not counted",
                                   "event syntax", "access to performance", "no such event", "not available")
                    if not any(reason in stderr.lower() for reason in unavailable):
                        raise RuntimeError(f"{name} failed. Inspect its raw log.")
                    status = "unavailable (see .err)"
                else:
                    status = "unreported (see .err)"
                    for line in stderr.splitlines():
                        fields = [field.strip() for field in line.split(";")]
                        if len(fields) < 3 or fields[2].split(":")[0] != event.split(":")[0]:
                            continue
                        unit, reported_event = fields[1:3]
                        try:
                            value = float(fields[0])
                            status = "ok"
                        except ValueError:
                            status = fields[0] or "unreported"
                        break
            if value is not None and event == "task-clock" and not unit:
                # The prior Pi perf build emitted raw ns here. Preserve the unlabeled units.
                unit = "unlabeled perf units"
            rows.append(dict(version=config[0], threads=config[1], event=event,
                             reported_event=reported_event, raw_prefix=name, value=value,
                             unit=unit or ("count" if value is not None else ""), per_frame=(
                                 value / iterations if value is not None else None), status=status))
    return rows


def measure(args):
    source = args.video.resolve(strict=True)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    raw = out / "raw"
    raw.mkdir()
    frame = out / "frame.ppm"
    info = dict(video=str(source), video_sha256=digest(source), frame_index=args.frame_index,
                binary_sha256=digest(BIN), repeats=args.repeats, kernel=platform.release(),
                model=read_text("/proc/device-tree/model"), governor=read_text(
                    "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"), initial_thermal=thermal())
    info["build"] = checked(raw, "build", [BIN, "build-info"]).strip()
    vector_log = ROOT / "build" / "vectorization.txt"
    if vector_log.is_file():
        shutil.copyfile(vector_log, raw / "vectorization.txt")
        shutil.copyfile(ROOT / "pipeline.cpp", raw / "pipeline.cpp")
    checked(raw, "extract", [BIN, "extract", source, args.frame_index, frame, out / "source.jpg"])
    info["frame_sha256"] = digest(frame)
    save_json(out / "setup.json", info)
    print("Comparing each version with the reference...", flush=True)
    validation = checked(raw, "verify", [BIN, "verify", frame])
    (out / "correctness.csv").write_text(validation)
    cases = list(csv.DictReader(validation.splitlines()))
    reference = next(r for r in cases if r["case"] == "ordinary_0" and r["version"] == "reference")
    expected = reference["checksum"]
    passed = {(r["version"], int(r["threads"])) for r in cases if r["case"] == "ordinary_0"
              and r["checksum"] == expected and r["different_pixels"] == "0"}
    if passed != set(CONFIGS):
        raise RuntimeError("Incomplete correctness results")
    for version, n in (("reference", 1), ("rolling", 4)):
        checked(raw, f"image_{version}", [BIN, "image", version, n, frame, out / f"{version}.png"])
    iterations = args.iterations
    if iterations is None:
        costs = []
        for config in CONFIGS:
            line = checked(raw, f"pilot_{config[0]}_{config[1]}", bench_args(config, frame, 12))
            costs.append(validated_output(line, config, 12, expected, 0)["ms_per_frame"])
        iterations = max(1, math.ceil(3500 / min(costs)))
    info.update(iterations=iterations, checksum=expected)
    save_json(out / "setup.json", info)
    trials = []
    for repeat in range(1, args.repeats + 1):
        print(f"Timing round {repeat}/{args.repeats}, {iterations} iterations", flush=True)
        order = list(CONFIGS)
        random.Random(4420 + repeat).shuffle(order)
        for config in order:
            name = f"timing_{repeat}_{config[0]}_{config[1]}"
            line = checked(raw, name, bench_args(config, frame, iterations), monitor=True)
            trials.append(dict(repeat=repeat, **validated_output(line, config, iterations, expected)))
        write_csv(out / "timings.csv", trials)
    summary = []
    for version, n in CONFIGS:
        values = [r["ms_per_frame"] for r in trials if r["version"] == version and r["threads"] == n]
        summary.append(dict(version=version, threads=n, runs=len(values), median_ms=statistics.median(values),
                            min_ms=min(values), max_ms=max(values)))
    for row in summary:
        row["speedup"] = summary[0]["median_ms"] / row["median_ms"]
    write_csv(out / "summary.csv", summary)
    print("Collecting the hardware counters...", flush=True)
    write_csv(out / "counters.csv", profile(raw, frame, iterations, expected))
    if digest(frame) != info["frame_sha256"] or digest(BIN) != info["binary_sha256"]:
        raise RuntimeError("Binary or saved frame changed during collection")
    write_report(out)
    save_json(out / "measurement_complete.json", {"configurations": len(summary), "runs": len(trials)})
    print(f"Finished fixed-frame measurements. See {out / 'report.html'}")


def video(args):
    out = args.out.resolve(strict=True)
    if not (out / "measurement_complete.json").is_file():
        raise RuntimeError("Complete the matching fixed-frame experiment first")
    info = json.loads((out / "setup.json").read_text())
    source = Path(info["video"]) if args.source is None else args.source.resolve()
    if digest(BIN) != info["binary_sha256"] or digest(source) != info["video_sha256"]:
        raise RuntimeError("Executable or source video differs from the measured experiment")
    with (out / "summary.csv").open() as stream:
        summary = list(csv.DictReader(stream))
    best = min(summary, key=lambda r: float(r["median_ms"]))
    config = (args.version, args.threads) if args.version else (best["version"], int(best["threads"]))
    if config not in CONFIGS:
        raise RuntimeError("Choose a configuration from the timing table")
    folder = out / f"video_{config[0]}_{config[1]}_{time.time_ns()}"
    folder.mkdir()
    # Keep a demo image made by the exact version/thread count selected for this video run.
    frame = out / "frame.ppm"
    if digest(frame) != info["frame_sha256"]:
        raise RuntimeError("The saved comparison frame changed since measurement")
    image_result = checked(folder, "selected_image", [BIN, "image", *config, frame, folder / "selected.png"])
    if image_result.strip() != "checksum=" + info["checksum"]:
        raise RuntimeError("Selected configuration's demo image differs from the verified frame output")
    cool_before(folder, "sustained", 60)
    record = json.loads(checked(folder, "sustained", [BIN, "video", *config, source], monitor=True, sustained=True))
    if (record["version"], record["threads"]) != config or record["frames"] <= 0:
        raise RuntimeError("Invalid video result")
    if record["wall_s"] < 300 and record["stop"] != "end_of_video":
        raise RuntimeError("Incomplete sustained run")
    save_json(folder / "result.json", record)
    write_report(out, record, folder.name)
    print(f"{record['frames']} frames, {record['wall_s']:.2f} s, {record['end_to_end_fps']:.3f} FPS including decode")

def resume_counters(args):
    out = args.out.resolve(strict=True)
    if (out / "measurement_complete.json").exists():
        raise RuntimeError("This measurement is already complete")
    info = json.loads((out / "setup.json").read_text())
    frame = out / "frame.ppm"
    if digest(BIN) != info["binary_sha256"] or digest(frame) != info["frame_sha256"]:
        raise RuntimeError("The binary or input changed since timing")
    with (out / "timings.csv").open() as stream:
        trials = list(csv.DictReader(stream))
    for v, n in CONFIGS:
        selected = [r for r in trials if r["version"] == v and int(r["threads"]) == n]
        if (sorted(int(r["repeat"]) for r in selected) != list(range(1, info["repeats"] + 1))
                or any(r["checksum"] != info["checksum"] or int(r["iterations"]) != info["iterations"]
                       or float(r["kernel_s"]) < 2 for r in selected)):
            raise RuntimeError("Incomplete or inconsistent timing trials")
    print("Resuming counters with the original binary and frame. New runs start at or below 65 C.", flush=True)
    write_csv(out/"counters.csv", profile(out/"raw", frame, info["iterations"], info["checksum"], resume=True))
    write_report(out)
    save_json(out/"measurement_complete.json", dict(configurations=len(CONFIGS), runs=len(trials)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    m = modes.add_parser("measure")
    m.add_argument("video", type=Path)
    m.add_argument("out", type=Path)
    m.add_argument("--frame-index", type=int, default=3600)
    m.add_argument("--iterations", type=int)
    m.add_argument("--repeats", type=int, default=5)
    v = modes.add_parser("video")
    v.add_argument("out", type=Path)
    v.add_argument("--source", type=Path)
    v.add_argument("--version", choices=["reference", "spawn", "pool", "rolling"])
    v.add_argument("--threads", type=int)
    resume = modes.add_parser("resume-counters")
    resume.add_argument("out", type=Path)
    args = parser.parse_args()
    if not BIN.is_file():
        parser.error("Build sobel with make first")
    if args.mode == "measure":
        if args.repeats < 5 or args.frame_index < 0 or (args.iterations is not None and args.iterations < 1):
            parser.error("Use at least five repeats, a nonnegative frame index and positive iterations")
        measure(args)
    elif args.mode == "resume-counters":
        resume_counters(args)
    else:
        if (args.version is None) != (args.threads is None):
            parser.error("Supply both --version and --threads, or omit both")
        video(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
