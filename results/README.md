# Raspberry Pi 4 measurements

- [Timing summary](summary.csv) and [all 65 timing trials](timings.csv)
- [Performance counters](counters.csv) and [306 correctness comparisons](correctness.csv)
- [Sustained video result](video-result.json) and [benchmark setup](setup.json)
- [Exact input frame](frame.ppm), [color preview](source.jpg), [reference edges](reference.png), and [rolling edges](selected.png)
- [Raw benchmark logs](raw-benchmark-logs.tar.gz) with original commands, stdout, stderr, thermal readings, and compiler diagnostics

Extract the raw logs from the repository root with `tar -xzf results/raw-benchmark-logs.tar.gz`. The `raw_prefix` column in counters.csv identifies the matching raw files.
