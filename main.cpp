#include "pipeline.hpp"

#include <opencv2/core/version.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <opencv2/videoio.hpp>
#include <sys/resource.h>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>

#ifndef BUILD_FLAGS
#define BUILD_FLAGS "unknown"
#endif

using Clock = std::chrono::steady_clock;
using Seconds = std::chrono::duration<double>;
void verifyAll(const cv::Mat& ordinary);

static int integer(const char* argument, int minimum) {
    std::string text(argument);
    std::size_t used = 0;
    const int n = std::stoi(text, &used);
    if (used != text.size() || n < minimum) throw std::invalid_argument("Invalid integer: " + text);
    return n;
}

static cv::Mat loadImage(const char* path) {
    cv::Mat frame = cv::imread(path, cv::IMREAD_COLOR | cv::IMREAD_IGNORE_ORIENTATION);
    if (frame.empty()) throw std::runtime_error(std::string("Cannot read image: ") + path);
    return frame;
}

static void saveImage(const char* path, const cv::Mat& image) {
    if (!cv::imwrite(path, image)) throw std::runtime_error(std::string("Cannot save image: ") + path);
}

static cv::VideoCapture openVideo(const char* path) {
    cv::VideoCapture video(path);
    if (!video.isOpened()) throw std::runtime_error(std::string("Cannot open video: ") + path);
    const double fps = video.get(cv::CAP_PROP_FPS);
    if (!std::isfinite(fps) || std::abs(fps - 60.0) > 0.2)
        throw std::runtime_error("Expected the course 4K 60 fps source (59.94 fps also accepted)");
    return video;
}

static void checkVideoFrame(const cv::Mat& frame) {
    if (frame.type() != CV_8UC3 || frame.rows != 2160 || (frame.cols != 3840 && frame.cols != 4096))
        throw std::runtime_error("Expected an unscaled 3840 or 4096 x 2160 BGR frame");
}

static void extract(const char* source, int index, const char* dest, const char* preview) {
    auto video = openVideo(source);
    if (index && (!video.set(cv::CAP_PROP_POS_FRAMES, index) ||
                  video.get(cv::CAP_PROP_POS_FRAMES) != index)) {
        video = openVideo(source);
        for (int i = 0; i < index; ++i)
            if (!video.grab()) throw std::runtime_error("Video ended before requested frame");
    }
    cv::Mat frame;
    if (!video.read(frame)) throw std::runtime_error("Cannot decode requested frame");
    checkVideoFrame(frame);
    saveImage(dest, frame);
    if (preview) {
        cv::Mat small;
        cv::resize(frame, small, {}, 640.0 / frame.cols, 640.0 / frame.cols, cv::INTER_AREA);
        saveImage(preview, small);
    }
    std::cout << "Saved frame " << index << " at " << frame.cols << " x " << frame.rows << '\n';
}

static rusage processUsage() {
    rusage usage{};
    if (getrusage(RUSAGE_SELF, &usage) != 0) throw std::runtime_error("Cannot read process resource usage");
    return usage;
}

static void bench(const std::string& name, int threads, const cv::Mat& frame, int iterations) {
    Pipeline pipeline(parseVersion(name), threads, frame.size());
    const cv::Mat& edges = pipeline.process(frame); // warm up outside timing
    const auto before = processUsage();
    const auto start = Clock::now();
    for (int i = 0; i < iterations; ++i) pipeline.process(frame);
    const double seconds = Seconds(Clock::now() - start).count();
    const auto after = processUsage();
    const auto hash = checksum(edges);
    std::cout << "{\"version\":\"" << name << "\",\"threads\":" << threads
              << ",\"iterations\":" << iterations << ",\"width\":" << frame.cols
              << ",\"height\":" << frame.rows << ",\"kernel_s\":" << seconds
              << ",\"ms_per_frame\":" << 1000 * seconds / iterations
              << ",\"voluntary_switches\":" << after.ru_nvcsw - before.ru_nvcsw
              << ",\"involuntary_switches\":" << after.ru_nivcsw - before.ru_nivcsw
              << ",\"minor_faults\":" << after.ru_minflt - before.ru_minflt
              << ",\"major_faults\":" << after.ru_majflt - before.ru_majflt
              << ",\"gray_bytes\":" << pipeline.grayBytes() << ",\"checksum\":\"" << hash << "\"}\n";
}

static void sustained(const std::string& name, int threads, const char* path) {
    cv::Mat frame;
    {
        auto warmup = openVideo(path);
        if (!warmup.read(frame)) throw std::runtime_error("Cannot decode first frame");
    }
    checkVideoFrame(frame);
    Pipeline pipeline(parseVersion(name), threads, frame.size());
    const cv::Mat& edges = pipeline.process(frame);
    auto video = openVideo(path);  // measure from frame zero, after warm-up
    const double expected = video.get(cv::CAP_PROP_FRAME_COUNT);
    const double sourceFps = video.get(cv::CAP_PROP_FPS);
    std::uint64_t frames = 0;
    double kernel = 0;
    std::string stop;
    const auto start = Clock::now();
    for (;;) {
        if (!video.read(frame)) {
            if (frames == 0 || (std::isfinite(expected) && expected > 0 && frames + 0.5 < expected))
                throw std::runtime_error("Decoder stopped before the advertised end of the video");
            stop = "end_of_video";
            break;
        }
        const auto beginKernel = Clock::now();
        pipeline.process(frame);
        kernel += Seconds(Clock::now() - beginKernel).count();
        ++frames;
        if (Clock::now() - start >= std::chrono::minutes(5)) {
            stop = "five_minutes";
            break;
        }
    }
    const double wall = Seconds(Clock::now() - start).count();
    std::cout << "{\"version\":\"" << name << "\",\"threads\":" << threads << ",\"frames\":" << frames
              << ",\"width\":" << edges.cols + 2 << ",\"height\":" << edges.rows + 2
              << ",\"source_fps\":" << sourceFps << ",\"wall_s\":" << wall << ",\"kernel_s\":" << kernel
              << ",\"end_to_end_fps\":" << frames / wall << ",\"kernel_fps\":" << frames / kernel
              << ",\"last_checksum\":\"" << checksum(edges) << "\",\"stop\":\"" << stop << "\"}\n";
}

int main(int argc, char** argv) {
    try {
        cv::setNumThreads(1); // processing workers are owned by Pipeline
        std::cout << std::setprecision(12);
        const std::string mode = argc > 1 ? argv[1] : "";
        if (mode == "build-info" && argc == 2) {
            std::cout << "Compiler " << __VERSION__ << "\nOpenCV " << CV_VERSION << "\nFlags " << BUILD_FLAGS << '\n';
        } else if (mode == "extract" && (argc == 5 || argc == 6)) {
            extract(argv[2], integer(argv[3], 0), argv[4], argc == 6 ? argv[5] : nullptr);
        } else if (mode == "verify" && argc == 3) {
            verifyAll(loadImage(argv[2]));
        } else if (mode == "bench" && argc == 6) {
            bench(argv[2], integer(argv[3], 1), loadImage(argv[4]), integer(argv[5], 1));
        } else if (mode == "image" && argc == 6) {
            const auto frame = loadImage(argv[4]);
            Pipeline pipeline(parseVersion(argv[2]), integer(argv[3], 1), frame.size());
            const cv::Mat& edges = pipeline.process(frame);
            saveImage(argv[5], edges);
            std::cout << "checksum=" << checksum(edges) << '\n';
        } else if (mode == "video" && argc == 5) {
            sustained(argv[2], integer(argv[3], 1), argv[4]);
        } else {
            std::cerr << "Usage:\n  sobel build-info\n  sobel extract VIDEO INDEX FRAME.ppm [PREVIEW.jpg]\n"
                      << "  sobel image VERSION THREADS FRAME OUTPUT.png\n  sobel verify FRAME\n"
                      << "  sobel bench VERSION THREADS FRAME ITERATIONS\n  sobel video VERSION THREADS VIDEO\n";
            return 2;
        }
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << '\n';
        return 1;
    }
    return 0;
}
