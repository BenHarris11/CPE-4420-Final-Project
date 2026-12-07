# Raspberry Pi 4 measurements

- [Summary](summary.csv) and [all 65 trials](timings.csv) include the fixed-frame median, range, speedup, and per-run measurements.
- [Performance counters](counters.csv) point to their matching raw files using the `raw_prefix` column.
- [Correctness results](correctness.csv) contain 306 comparisons with zero differing pixels. See the [color input](source.jpg), [reference edges](reference.png), and [selected rolling output](selected.png).
- [Video result](video-result.json) records the five-minute 4K run. [Setup](setup.json) identifies the build, source video, and [exact sample frame](frame.ppm.gz).
- [Raw benchmark logs](raw-benchmark-logs.tar.gz) preserve the commands, stdout, stderr, thermal data, compiler diagnostics, and sustained video run. Run `tar -xzf results/raw-benchmark-logs.tar.gz` from the repository root to restore the original paths.

