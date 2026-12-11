#pragma once
/*
 * u2r_cloth_lane.hpp
 * ====================
 * Solves an avatar's cloths on a thread of its own, so the frame that asks does not wait for the solver (which costs
 * milliseconds: on the drawing thread it stalls the GPU). The caller hands over this frame's pose and takes what the
 * pose before it gave: the offsets are relative to the posed mesh, so the body stays exact and only the cloth's own
 * motion is one frame behind.
 */

#include <chrono>
#include <condition_variable>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>

#include "u2r_cloth_sim.hpp"

namespace u2r_cloth {

// One frame of one avatar. `bones` and `hidden` have an entry per sheet
struct Job {
    const std::vector<Sheet>* sheets = nullptr;  // must outlive the lane's thread
    std::vector<std::vector<Mat34>> bones;       // sheet.bones order, in ped space; empty: the sheet keeps its state
    std::vector<char> hidden;                    // 1: switched off, not solved; it starts over from the pose later
    Mat34 ped;
    float seconds = 0.0f;
    uint32_t vertexCount = 0u;
};

class Lane {
public:
    Lane() : shared_(std::make_shared<Shared>()) { std::thread(&Lane::Run, shared_).detach(); }

    // Waits for the frame being solved, if any. Only then may the caller touch Next(), Offsets() or Restart()
    void Finish() {
        std::unique_lock<std::mutex> lock(shared_->mutex);
        shared_->done.wait(lock, [this] { return !shared_->busy; });
    }
    Job& Next() { return shared_->job; }
    // What the last solved frame moved, 3 floats per exported vertex (empty: nothing was solved). Swap it out
    std::vector<float>& Offsets() { return shared_->offsets; }
    void Restart() {
        shared_->states.clear();
        shared_->offsets.clear();
    }
    void Start() {
        {
            std::lock_guard<std::mutex> lock(shared_->mutex);
            shared_->busy = true;
        }
        shared_->wake.notify_one();
    }
    double SolveMillis() const { return shared_->solveMillis; }  // of the last solved frame

private:
    struct Shared {  // owned by the thread too: a lane that goes away leaves it asleep, with nothing dangling
        std::mutex mutex;
        std::condition_variable wake, done;
        bool busy = false;
        Job job;
        std::vector<State> states;
        std::vector<float> offsets;
        double solveMillis = 0.0;
    };

    static void Solve(Shared& shared) {
        const Job& job = shared.job;
        const std::vector<Sheet>& sheets = *job.sheets;
        shared.states.resize(sheets.size());
        shared.offsets.assign(static_cast<size_t>(job.vertexCount) * 3u, 0.0f);
        bool solved = false;
        for (size_t index = 0; index < sheets.size(); ++index) {
            if (job.hidden[index]) {
                shared.states[index] = State{};
                continue;
            }
            if (job.bones[index].empty()) continue;
            Advance(sheets[index], shared.states[index], job.bones[index].data(), job.ped, job.seconds);
            AddOffsets(sheets[index], shared.states[index], shared.offsets);
            solved = true;
        }
        if (!solved) shared.offsets.clear();
    }

    static void Run(std::shared_ptr<Shared> shared) {
        for (;;) {
            {
                std::unique_lock<std::mutex> lock(shared->mutex);
                shared->wake.wait(lock, [&shared] { return shared->busy; });
            }
            const auto started = std::chrono::steady_clock::now();
            Solve(*shared);
            shared->solveMillis = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - started).count();
            {
                std::lock_guard<std::mutex> lock(shared->mutex);
                shared->busy = false;
            }
            shared->done.notify_all();
        }
    }

    std::shared_ptr<Shared> shared_;
};

// 1 when every vertex the sheet moves is switched off (`vertices`: 1 per hidden exported vertex)
inline bool SheetHidden(const Sheet& sheet, const std::vector<char>& vertices) {
    for (const Bound& bound : sheet.bound) {
        if (bound.vertex >= vertices.size() || !vertices[bound.vertex]) return false;
    }
    return !sheet.bound.empty();
}

}  // namespace u2r_cloth
