#include "pipeline.hpp"

#include <algorithm>
#include <cstdlib>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using Byte = std::uint8_t;

// Independent small-image oracle: dot products with literal 3 x 3 masks.
static cv::Mat oracle(const cv::Mat& color) {
    constexpr int kx[3][3] = {{-1,0,1}, {-2,0,2}, {-1,0,1}};
    constexpr int ky[3][3] = {{-1,-2,-1}, {0,0,0}, {1,2,1}};
    cv::Mat out(color.rows - 2, color.cols - 2, CV_8UC1);
    for (int y = 0; y < out.rows; ++y) {
        for (int x = 0; x < out.cols; ++x) {
            int gx = 0, gy = 0;
            for (int i = 0; i < 3; ++i) {
                for (int j = 0; j < 3; ++j) {
                    const auto p = color.at<cv::Vec3b>(y+i, x+j);
                    const int g = (19*p[0] + 183*p[1] + 54*p[2] + 128) / 256;
                    gx += g * kx[i][j];
                    gy += g * ky[i][j];
                }
            }
            out.at<Byte>(y,x) = static_cast<Byte>(std::min(255, std::abs(gx) + std::abs(gy)));
        }
    }
    return out;
}

static cv::Mat pattern(cv::Size size, int n) {
    cv::Mat backing(size.height + 2, size.width + 7, CV_8UC3);
    cv::Mat roi = backing(cv::Rect(2, 1, size.width, size.height)); // padded row stride
    cv::RNG random(4420 + n);
    for (int y = 0; y < roi.rows; ++y) {
        for (int x = 0; x < roi.cols; ++x) {
            cv::Vec3b p(0, 0, 0);
            if (n == 1) p = cv::Vec3b(37, 37, 37);
            if (n == 2) p = cv::Vec3b((x + 3*y) % 60, (2*y + x) % 70, (3*x + y) % 75);
            if (n == 3 && x == roi.cols / 2 && y == roi.rows / 2) p = cv::Vec3b(255,255,255);
            if (n == 4) for (int c = 0; c < 3; ++c) p[c] = static_cast<Byte>(random.uniform(0,256));
            roi.at<cv::Vec3b>(y,x) = p;
        }
    }
    return roi;
}

static void compare(const std::string& label, const std::string& version, int threads,
                    const cv::Mat& expected, const cv::Mat& actual, std::uint64_t expectedHash) {
    if (actual.size() != expected.size() || actual.type() != CV_8UC1)
        throw std::runtime_error(label + ": output dimensions or type differ");
    const auto hash = checksum(actual);
    std::size_t count = 0;
    int maximum = 0;
    std::ostringstream locations;
    for (int y = 0; y < actual.rows; ++y) {
        const Byte* a = actual.ptr<Byte>(y);
        const Byte* e = expected.ptr<Byte>(y);
        for (int x = 0; x < actual.cols; ++x) {
            if (a[x] == e[x]) continue;
            if (++count <= 8) locations << " (" << x << ',' << y << ": " << +e[x] << " -> " << +a[x] << ')';
            maximum = std::max(maximum, std::abs(e[x] - a[x]));
        }
    }
    std::cout << label << ',' << version << ',' << threads << ',' << expectedHash << ',' << hash
              << ',' << count << ',' << maximum << '\n';
    if (count || hash != expectedHash)
        throw std::runtime_error(label + " " + version + " " + std::to_string(threads) +
            "T: differing pixels=" + std::to_string(count) + ", max difference=" + std::to_string(maximum) +
            ". First (x,y: expected -> actual):" + locations.str());
}

static void compareVersions(const std::string& label, const std::vector<cv::Mat>& inputs,
                            const std::vector<cv::Mat>& expected, const std::vector<std::uint64_t>& hashes) {
    for (const std::string version : {"reference", "spawn", "pool", "rolling"}) {
        for (int threads : {1, 2, 4, 8}) {
            if (version == "reference" && threads != 1) continue;
            Pipeline candidate(parseVersion(version), threads, inputs.front().size());
            for (std::size_t f = 0; f < inputs.size(); ++f) {
                compare(label + "_" + std::to_string(f), version, threads, expected[f],
                        candidate.process(inputs[f]), hashes[f]);
            }
        }
    }
}

static void suite(const std::string& label, const std::vector<cv::Mat>& inputs, bool useOracle) {
    Pipeline reference(Version::reference, 1, inputs.front().size());
    std::vector<cv::Mat> expected;
    std::vector<std::uint64_t> hashes;
    for (const auto& frame : inputs) {
        expected.push_back(reference.process(frame).clone());
        hashes.push_back(checksum(expected.back()));
    }
    for (std::size_t f = 0; useOracle && f < inputs.size(); ++f) {
        const cv::Mat truth = oracle(inputs[f]);
        compare(label + "_" + std::to_string(f), "reference_vs_oracle", 1, truth, expected[f], checksum(truth));
    }
    compareVersions(label, inputs, expected, hashes);
}

static void workedExample() {
    // Each input row is a solid color in OpenCV's BGR order.
    const cv::Scalar rows[] = {{0,0,0}, {255,0,0}, {0,0,255}, {0,128,0}, {0,0,128}};
    cv::Mat frame(5, 3, CV_8UC3);
    for (int y = 0; y < frame.rows; ++y) frame.row(y).setTo(rows[y]);
    // Grays: 0,19,54,92,27. Each Gy is four times (bottom gray - top gray).
    // These literals are independent of both the reference and the checksum routine.
    const cv::Mat expected = (cv::Mat_<Byte>(3, 1) << 216, 255, 108);
    compareVersions("color_rows", {frame}, {expected}, {0x258d3c1c8d7824acULL});
}

void verifyAll(const cv::Mat& ordinary) {
    std::cout << "case,version,threads,reference_checksum,checksum,different_pixels,max_difference\n";
    workedExample();
    for (const cv::Size size : {cv::Size(3,3), cv::Size(3,13), cv::Size(17,5), cv::Size(31,19)}) {
        std::vector<cv::Mat> inputs;
        // Change frame content between submissions, finish with black to expose stale output.
        for (int n : {1,2,3,4,0}) inputs.push_back(pattern(size,n));
        suite(std::to_string(size.width) + "x" + std::to_string(size.height), inputs, true);
    }
    suite("ordinary", {ordinary}, false);
}
