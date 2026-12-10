# Raspberry Pi 4 measurements

- [Summary](summary.csv) and [all 65 trials](timings.csv) include the fixed-frame median, range, speedup, and per-run measurements.
- [Performance counters](counters.csv) point to their matching raw files using the `raw_prefix` column.
- [Correctness results](correctness.csv) contain 306 comparisons with zero differing pixels.
- [Setup](setup.json) identifies the build, source video, and comparison frame index and checksum.
- [Raw benchmark logs](raw-benchmark-logs.tar.gz) preserve the timing and perf commands, stdout, stderr, thermal data, and compiler diagnostics. Run `tar -xzf results/raw-benchmark-logs.tar.gz` from the repository root to restore the original paths.

