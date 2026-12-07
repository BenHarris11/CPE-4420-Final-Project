CPE 4420 final project | Ben Harris
Grayscale and Sobel on the Raspberry Pi

The December 3 Raspberry Pi measurements are in results/. Start with the
final report PDF or its editable HTML companion at the top of this folder.
For a fresh run, use the original 4K 60 fps Big Buck Bunny course video
and choose a new output directory, such as results_repeat.

Video identification
--------------------
The downloaded Sunflower 2160p60 file is named Video.mp4 in its extracted
folder. Its video track lists 3840 x 2160, 60 fps, 38,072 frames and about
10 minutes 35 seconds. The file is 673,223,862 bytes. Its SHA-256 is
35db9a007021f1b0066993e1d2c4448c83a8b279f799c97d33cbba73980a8a36.
The measurement command saves the hash of the actual Pi input in setup.json.
These track details identify the source. Processing FPS comes from the Pi run.

Build and run
-------------
On the Pi, unpack the project, enter Final_Project_Ben_Harris and run:

    make
    python3 experiment.py measure "/path/to/course/Big Buck Bunny.mp4" results_repeat
    python3 experiment.py video results_repeat

Replace the quoted video path with the actual course file. Requirements are
a C++17 compiler (g++), make, pkg-config, OpenCV 4 development libraries with
video decoding, and Python 3.8 or newer. The Python scripts use the standard
library. Build once for all four versions. The Makefile uses -O3 and pthreads.

The first Python command saves frame 3600 (one minute in), runs correctness checks, writes
two inspectable PNGs, sets one common iteration count, collects five timing
runs per configuration, and attempts eight perf events separately for each.
The included scene_frame_3600.jpg shows the rabbit outside its burrow. Fur,
grass and rocks provide edges across the frame. The Pi decodes the full-size
frame for comparisons and saves its own source.jpg preview alongside the PNGs.
It stops if outputs differ. It requires a new results directory so the raw
evidence from an earlier run is preserved. Frame numbers start at zero.
To set the count manually, append --iterations N. To change the selected
frame or collect more runs, use --frame-index N or --repeats N.

The second Python command runs the lowest-median configuration on the real
video for five minutes or through the last frame, whichever comes first.
It uses the same source video and binary as the fixed-frame experiment.
To compare a specific measured configuration on the video, run, for example:

    python3 experiment.py video results --version rolling --threads 4

Each video run gets a new raw folder. Compare end-to-end FPS across selections
if fixed-frame times are close. The generated report shows the most recent
selected run. If the video was moved, append --source "/new/path/video.mp4".

Perf and temperatures
---------------------
Use perf from the Pi's operating system when available. On Ben's Pi, if the
Lab 7 user-local perf is still the one in use, run these lines in the same
shell before starting the experiment:

    perf_dir="$HOME/CPE4420/lab7_20261113/perf_package/extracted/usr"
    export PATH="$perf_dir/bin:$PATH"
    export LD_LIBRARY_PATH="$perf_dir/lib/aarch64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

The collector runs with the current user's permissions. It records each
unavailable event and preserves perf's explanation. Timing is uninstrumented.
Each counter is a whole-command observation, one event per run, with user-mode
hardware counts. Divide by the fixed iteration count for approximate counts
per frame. The saved unit for task-clock is the unit printed by perf. If the
unit is blank, keep the value labeled as raw units until its scale is known.

The four operating-system events are task-clock, context-switches,
cpu-migrations and page-faults. counters.csv keeps perf's returned event
name and any scope suffix. A user-only scheduling zero needs qualification.
For a second source, timings.csv includes voluntary and involuntary switches
and minor and major faults from Linux getrusage across the measured loop.
This source counts all process threads and does not supply CPU migrations.

The normal GCC build saves optimization diagnostics for the pipeline object
that is linked into the measured program. The collector archives those
diagnostics and the matching row-kernel source. To explain vectorization,
locate the inner pixel loop of grayRow and sobelRow in raw/pipeline.cpp.
Use the matching lines in raw/vectorization.txt to explain what GCC did
and why. A missed outer band loop alone tells little about its inner loop.
Keep the actual evidence if GCC vectorizes some inlined copies and misses others.

The runner logs CPU temperature and vcgencmd throttling flags before and after
each measured command and every ten seconds during longer runs. Missing readings
are recorded as null. Active limits or a newly latched limit abort that result.
Already-latched flags are retained. If a run stops, inspect its .err and thermal
log. Once the five timing rounds have finished, resume an interrupted counter
collection with:

    python3 experiment.py resume-counters results

This preserves complete counter logs and waits for a temperature at or below
65 C before each new counter command. It records retries under new filenames.
The sustained video run starts at or below 60 C and keeps thermal readings
throughout so any limit observed during 4K playback can be reported.

Use a new folder for a fresh timing series. If a loop was under two seconds,
increase --iterations for the whole series. For a failed video run, rerun the
video command after addressing the problem.

Individual program commands
---------------------------
Run each from this directory, after building. The extract command requires the
4K course video. Image, verify and bench also accept ordinary images >= 3 x 3.

    ./sobel extract "/path/to/course/Big Buck Bunny.mp4" 3600 frame.ppm
    ./sobel verify frame.ppm
    ./sobel image reference 1 frame.ppm reference.png
    ./sobel image rolling 4 frame.ppm rolling.png
    ./sobel bench rolling 4 frame.ppm 300
    ./sobel video rolling 4 "/path/to/course/Big Buck Bunny.mp4"

The direct bench command prints version, threads, iterations, dimensions,
kernel seconds, ms/frame, grayscale scratch bytes and output FNV-1a. Use
the experiment script for the complete, correctness-gated comparison.

How the comparison works
------------------------
reference  One calling thread, full-frame gray pass followed by Sobel.
spawn      Lab 6 design. Workers fill private full bands and join each frame.
pool       Same full bands, persistent workers. Compare with spawn at equal N.
rolling    Same worker pool, three rotating grayscale rows per nonempty band.
           Compare with pool at equal N. This is the proposal's final candidate.

Every version uses the integer Lab 6 grayscale formula and cropped L1 Sobel.
Only the output rows are partitioned. A worker that owns output [a,b)
reads source rows [a,b+2). Adjacent bands share two read-only source rows.
At width W and height H, with N nonempty bands, full bands store
W*(H-2+2*N) gray bytes. Rolling uses 3*W*N. Both write the same output size.

Files
-----
pipeline.hpp/.cpp     Both kernels, band ownership, thread startup and worker pool
main.cpp              Image, benchmark, original-resolution video and extract modes
verify.cpp            Worked color-row example, padded inputs, mask oracle, pixel diagnostics
experiment.py         Validation, fixed-frame timing, counters and sustained video run
reporting.py          Fills report tables from a completed measurement directory
Report_Draft.html     Editable printable report draft with pending evidence marked
Demo_and_Reflection.txt  Demo cues and individual reflection prompts

Files produced later
--------------------
results/setup.json          Pi, build, video/frame/binary hashes and experiment settings
results/correctness.csv     Reference and measured hashes, max error and unequal pixels
results/frame.ppm           Exact full-resolution input for fixed-frame comparisons
results/source.jpg          Color preview of the actual selected frame
results/reference.png       Sequential edges for visual inspection
results/rolling.png         Four-worker rolling edges for visual inspection
results/timings.csv         Each independent timing and output checksum
results/summary.csv         Median, min, max and speedup for all 13 configurations
results/counters.csv        Counter values, units, values per timed frame and availability
results/raw/                Exact commands, stdout, stderr, thermal logs and pilot runs
results/raw/vectorization.txt  GCC messages from the pipeline build
results/video_*/            Sustained run commands, raw logs, FPS result and selected.png
results/report.html         Report with evidence filled in from this experiment

Open the HTML report in a browser. Print to PDF using Letter paper and turn
off browser headers and footers. For final edits, copy report.html first:
the next sustained video run regenerates it. Finish the recommendation from
the Pi evidence and write the individual reflection in your own words.
