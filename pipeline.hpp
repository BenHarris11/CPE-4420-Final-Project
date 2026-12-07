#pragma once

#include <opencv2/core.hpp>
#include <condition_variable>
#include <cstdint>
#include <exception>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

enum class Version { reference, spawn, pool, rolling };
Version parseVersion(const std::string& name);
std::uint64_t checksum(const cv::Mat& edges);

// One caller submits one frame at a time. The output stays valid until the next call.
class Pipeline {
public:
    Pipeline(Version version, int threads, cv::Size size);
    ~Pipeline();
    Pipeline(const Pipeline&) = delete;
    Pipeline& operator=(const Pipeline&) = delete;
    const cv::Mat& process(const cv::Mat& color);
    std::size_t grayBytes() const;

private:
    struct Band {
        int begin, end;  // [begin, end) in the cropped output
        cv::Mat gray;
        std::exception_ptr error;
    };
    void processBand(const cv::Mat& color, Band& band);
    void runWorker(const cv::Mat& color, int id) noexcept;
    void waitForFrames(int id);
    void stopPool();
    void joinWorkers();

    Version version_;
    cv::Size size_;
    cv::Mat output_;
    std::vector<Band> bands_;
    std::vector<std::thread> workers_;
    std::mutex mutex_;
    std::condition_variable ready_, finished_;
    const cv::Mat* frame_ = nullptr;
    std::uint64_t generation_ = 0;
    int pending_ = 0;
    bool stopping_ = false;
};
