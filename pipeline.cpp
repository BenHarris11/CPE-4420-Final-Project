#include "pipeline.hpp"

#include <algorithm>
#include <cstdlib>
#include <stdexcept>
#include <utility>

using Byte = std::uint8_t;

Version parseVersion(const std::string& name) {
    if (name == "reference") return Version::reference;
    if (name == "spawn") return Version::spawn;
    if (name == "pool") return Version::pool;
    if (name == "rolling") return Version::rolling;
    throw std::invalid_argument("Version must be reference, spawn, pool, or rolling");
}

std::uint64_t checksum(const cv::Mat& edges) {
    if (edges.type() != CV_8UC1) throw std::invalid_argument("Expected 8-bit grayscale");
    std::uint64_t hash = 14695981039346656037ULL;
    for (int y = 0; y < edges.rows; ++y) {
        const Byte* row = edges.ptr<Byte>(y);
        for (int x = 0; x < edges.cols; ++x) {
            hash ^= row[x];
            hash *= 1099511628211ULL;
        }
    }
    return hash;
}

// Lab 6 arithmetic. OpenCV stores the color channels in blue, green, red order.
static void grayRow(const cv::Mat& image, int y, Byte* dest) {
    const cv::Vec3b* src = image.ptr<cv::Vec3b>(y);
    for (int x = 0; x < image.cols; ++x) {
        dest[x] = static_cast<Byte>((54 * src[x][2] + 183 * src[x][1] + 19 * src[x][0] + 128) >> 8);
    }
}

static void sobelRow(const Byte* top, const Byte* mid, const Byte* bot, int width, Byte* dest) {
    for (int x = 1; x < width - 1; ++x) {
        const int gx = -top[x-1] + top[x+1] - 2*mid[x-1] + 2*mid[x+1] - bot[x-1] + bot[x+1];
        const int gy = -top[x-1] - 2*top[x] - top[x+1] + bot[x-1] + 2*bot[x] + bot[x+1];
        dest[x-1] = static_cast<Byte>(std::min(255, std::abs(gx) + std::abs(gy)));
    }
}

Pipeline::Pipeline(Version version, int threads, cv::Size size) : version_(version), size_(size) {
    if (size.width < 3 || size.height < 3) throw std::invalid_argument("Input must be at least 3 x 3");
    if (threads < 1 || threads > 64 || (version == Version::reference && threads != 1))
        throw std::invalid_argument("Use 1 thread for reference, 1 through 64 for other versions");
    output_.create(size.height - 2, size.width - 2, CV_8UC1);
    bands_.reserve(threads);
    workers_.reserve(threads);
    for (int id = 0; id < threads; ++id) {
        const int begin = static_cast<int>(std::int64_t(id) * output_.rows / threads);
        const int end = static_cast<int>(std::int64_t(id + 1) * output_.rows / threads);
        Band band{begin, end, {}, {}};
        if (end > begin) {
            const int grayRows = version == Version::rolling ? 3 : end - begin + 2;
            band.gray.create(grayRows, size.width, CV_8UC1);
        }
        bands_.push_back(std::move(band));
    }
    if (version == Version::pool || version == Version::rolling) {
        try {
            for (int id = 0; id < threads; ++id) workers_.emplace_back(&Pipeline::waitForFrames, this, id);
        } catch (...) {
            stopPool();
            throw;
        }
    }
}

void Pipeline::processBand(const cv::Mat& color, Band& band) {
    if (band.begin == band.end) return;
    if (version_ == Version::rolling) {
        Byte* top = band.gray.ptr<Byte>(0);
        Byte* mid = band.gray.ptr<Byte>(1);
        Byte* bot = band.gray.ptr<Byte>(2);
        grayRow(color, band.begin, top);
        grayRow(color, band.begin + 1, mid);
        for (int y = band.begin; y < band.end; ++y) {
            grayRow(color, y + 2, bot);
            sobelRow(top, mid, bot, size_.width, output_.ptr<Byte>(y));
            Byte* oldest = top;
            top = mid;
            mid = bot;
            bot = oldest;
        }
        return;
    }

    // With one reference band this is the original full-image, two-pass algorithm.
    for (int r = 0; r < band.gray.rows; ++r) grayRow(color, band.begin + r, band.gray.ptr<Byte>(r));
    for (int y = band.begin; y < band.end; ++y) {
        const int r = y - band.begin;
        sobelRow(band.gray.ptr<Byte>(r), band.gray.ptr<Byte>(r+1), band.gray.ptr<Byte>(r+2),
                 size_.width, output_.ptr<Byte>(y));
    }
}

void Pipeline::runWorker(const cv::Mat& color, int id) noexcept {
    Band& band = bands_[id];
    band.error = nullptr;
    try {
        processBand(color, band);
    } catch (...) {
        band.error = std::current_exception();
    }
}

void Pipeline::waitForFrames(int id) {
    std::uint64_t seen = 0;
    std::unique_lock<std::mutex> lock(mutex_);
    for (;;) {
        ready_.wait(lock, [&] { return stopping_ || generation_ != seen; });
        if (stopping_) return;
        seen = generation_;
        const cv::Mat* frame = frame_;
        lock.unlock();
        runWorker(*frame, id);
        lock.lock();
        if (--pending_ == 0) finished_.notify_one();
    }
}

const cv::Mat& Pipeline::process(const cv::Mat& color) {
    if (color.type() != CV_8UC3 || color.size() != size_)
        throw std::invalid_argument("Input type or frame dimensions changed");
    if (version_ == Version::reference) {
        processBand(color, bands_.front());
        return output_;
    }
    if (version_ == Version::spawn) {
        try {
            for (int id = 0; id < static_cast<int>(bands_.size()); ++id)
                workers_.emplace_back([this, &color, id] { runWorker(color, id); });
        } catch (...) {
            joinWorkers();
            throw;
        }
        joinWorkers();
    } else {
        std::unique_lock<std::mutex> lock(mutex_);
        frame_ = &color;
        pending_ = static_cast<int>(bands_.size());
        ++generation_;
        ready_.notify_all();
        finished_.wait(lock, [&] { return pending_ == 0; });
        frame_ = nullptr;
    }
    for (const auto& band : bands_) if (band.error) std::rethrow_exception(band.error);
    return output_;
}

void Pipeline::joinWorkers() {
    for (auto& worker : workers_) worker.join();
    workers_.clear();
}

void Pipeline::stopPool() {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        stopping_ = true;
    }
    ready_.notify_all();
    joinWorkers();
}

Pipeline::~Pipeline() { stopPool(); }

std::size_t Pipeline::grayBytes() const {
    std::size_t total = 0;
    for (const auto& band : bands_) total += band.gray.total(); // CV_8UC1
    return total;
}
