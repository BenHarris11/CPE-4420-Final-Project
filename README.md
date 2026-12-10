# CPE 4420 Final Project

Ben Harris compared four designs for 4K grayscale and Sobel edge detection on a Raspberry Pi 4. The reference runs sequentially. The other versions create workers per frame, reuse workers with full-band grayscale buffers, or reuse workers with three rolling grayscale rows per worker.

Four rolling workers had the best fixed-frame median at **10.956 ms/frame**, a **3.53× speedup** over the sequential reference. A five-minute run on 4K Big Buck Bunny reached **46.49 FPS** for grayscale and Sobel and **13.71 FPS** including decoding. All **306 correctness comparisons** passed.

## Build and run

Use a Linux Raspberry Pi with a C++17 compiler, GNU Make, pkg-config, OpenCV 4 development headers, and Python 3.8 or newer. The counter collection uses Linux `perf`.

```sh
make
./sobel extract "/path/to/course/Video.mp4" 3600 frame.ppm
./sobel verify frame.ppm
python3 experiment.py measure "/path/to/course/Video.mp4" results_repeat
python3 experiment.py video results_repeat
```

Use the original 4K 60 FPS course movie. The extract command recreates the comparison frame from the video. See the [full run instructions](README.txt) for options and thermal monitoring.

## Project files

| File or folder | Contents |
| --- | --- |
| [pipeline.cpp](pipeline.cpp), [main.cpp](main.cpp), [verify.cpp](verify.cpp) | All four configurations, benchmark interface, and pixel correctness tests |
| [results/](results) | Measured timings, counters, and correctness comparisons |
| [Raw logs](results/raw-benchmark-logs.tar.gz) | Original timing and perf command files, outputs, thermal readings, and compiler diagnostics. Extract from the repository root to restore their original paths. |

The benchmark video is [Big Buck Bunny, Sunflower version](https://bbb3d.renderfarming.net/), credited to the Blender Foundation and Janus B. Kristensen. [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)

