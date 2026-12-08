#pragma once
/*
 * u2r_manifest_loader.hpp
 * ==========================
 * Reads `animator_manifest.json` off the game's script thread. Parsing the tree and freeing it took about 180 ms in one
 * frame when the character changed, so both happen on their own threads and the caller asks again each frame.
 * The same thread pulls the bundle's other files into the system's file cache: the pose pack, icons and sounds are
 * read later on game threads, where a cold hard disk costs tens of milliseconds.
 */

#include <windows.h>

#include <atomic>
#include <fstream>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#include "u2r_animator_json.hpp"

namespace gtav_vtoon {

class U2RManifestLoader {
public:
    // nullptr while the manifest of `bundleDir` is still being read, or when it cannot be read (`outUnreadable`)
    std::shared_ptr<const JsonValue> Request(const std::string& bundleDir, bool& outUnreadable) {
        outUnreadable = false;
        if (!job_ || job_->bundleDir != bundleDir) {
            job_ = std::make_shared<Job>();
            job_->bundleDir = bundleDir;
            job_->tree = std::shared_ptr<JsonValue>(new JsonValue(), [](JsonValue* dead) {
                std::thread([dead]() { delete dead; }).detach();
            });
            std::thread([job = job_]() {
                const bool parsed = ParseJsonFile(job->bundleDir + "animator_manifest.json", *job->tree);
                WarmFile(job->bundleDir + "animator_poses.bin");  // read as soon as the bundle is taken
                WarmFile(job->bundleDir + "animator_icons.png");
                job->state.store(parsed ? kReady : kUnreadable, std::memory_order_release);
                WarmFolder(job->bundleDir + "audio\\");
            }).detach();
            return nullptr;
        }
        const int state = job_->state.load(std::memory_order_acquire);
        if (state == kReading) return nullptr;
        std::shared_ptr<const JsonValue> result;
        if (state == kReady) result = job_->tree;
        outUnreadable = state == kUnreadable;
        job_.reset();
        return result;
    }

private:
    static constexpr int kReading = 0;
    static constexpr int kReady = 1;
    static constexpr int kUnreadable = 2;

    static void WarmFile(const std::string& filePath) {
        std::ifstream stream(filePath, std::ios::binary);
        std::vector<char> chunk(1u << 16);
        while (stream.read(chunk.data(), static_cast<std::streamsize>(chunk.size()))) {}
    }

    static void WarmFolder(const std::string& folderPath) {
        WIN32_FIND_DATAA found{};
        const HANDLE search = FindFirstFileA((folderPath + "*").c_str(), &found);
        if (search == INVALID_HANDLE_VALUE) return;
        do {
            if (!(found.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) WarmFile(folderPath + found.cFileName);
        } while (FindNextFileA(search, &found));
        FindClose(search);
    }

    struct Job {
        std::string bundleDir;
        std::shared_ptr<JsonValue> tree;
        std::atomic<int> state{kReading};
    };

    std::shared_ptr<Job> job_;
};

}  // namespace gtav_vtoon
