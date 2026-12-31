// Offline test of the simulation origin of the PhysBones solver (RebaseToSimOrigin + ComputeChainMatrices of gtav_physbones_solver.hpp), shared with the Legacy.
// Enhanced, 30/12/2026: the ribbons of Sophina (two bones, the second 6.5 mm from the first) shook all the time at the airport (y -3044) and not near the map's origin.
// float32 steps are 0.24 mm there and the solver added the ped's world position to every point and subtracted the points again each frame: one step of the grid turns a segment of
// 6.5 mm by 2 degrees. The chains now simulate relative to a point near the ped. This test runs the REAL solver on representative ribbon and ear data (the bone_0/bone_1 geometry of ig_marnie in GTAVPhysBones.ini)
// with the ped standing, walking over several rebases and teleporting, near the origin and at the airport, and wants the same chain in both places.
// Run by enhanced/test_physbones_precision.py (the suite compiles it with Visual Studio's cl.exe: the solver includes windows.h) and prints PASS/FAIL lines.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <limits>
#include <cstring>
#include <utility>
#include <vector>

#include "gtav_physbones_solver.hpp"

using namespace gtav_physbones;

namespace {

int failures = 0;

void Check(bool condition, const char* what) {
    if (condition) {
        std::printf("PASS %s\n", what);
    } else {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}

constexpr double kPi = 3.14159265358979;
constexpr double kRate = 144.0;  // frames per second of the run

struct Spec {
    const char* name;
    int parentTag;
    float rootPos[3];
    float rootRot[4];
    float tipPos[3];
    float tipRot[4];
};

// the ig_marnie sections of GTAVPhysBones.ini (bone_0/bone_1 local_pos and local_rot)
const Spec kShoeRibbon{"shoe ribbon", 63931, {0.4214130f, 0.0045589f, -0.0460999f}, {-0.4902731f, 0.4380808f, 0.5453662f, 0.5198973f}, {0.0f, 0.0064657f, 0.0f}, {-0.1053526f, -0.5650027f, -0.8079978f, 0.1296627f}};
const Spec kHeadRibbon{"head ribbon", 31086, {0.1879375f, 0.0085334f, 0.0952561f}, {-0.5029025f, -0.5441746f, -0.3612703f, 0.5660804f}, {0.0f, 0.0064654f, 0.0f}, {0.3120996f, 0.5099147f, -0.7658688f, 0.2366978f}};
const Spec kEar{"ear", 31086, {0.1933735f, -0.0766961f, 0.0912163f}, {-0.0752013f, -0.8058406f, -0.5673128f, 0.1520593f}, {0.0f, 0.0680047f, 0.0f}, {-0.0007542f, -0.0051306f, -0.0136462f, 0.9998935f}};

PhysBoneChain MakeChain(const Spec& spec, bool isEar) {
    PhysBoneChain chain;
    chain.name = spec.name;
    chain.parentBoneTag = spec.parentTag;
    chain.pull = isEar ? 0.30f : 0.28f;
    chain.spring = isEar ? 0.20f : 0.28f;
    chain.stiffness = 0.2f;
    chain.immobile = 0.9f;
    chain.immobileType = 1;
    chain.limitType = isEar ? 1 : 2;
    chain.maxAngleX = 20.0f;
    chain.maxAngleZ = isEar ? 8.0f : 45.0f;
    chain.isAnimated = 0;
    BoneNodeCfg root, tip;
    root.maxAngleDeg = tip.maxAngleDeg = 20.0f;
    root.joints = tip.joints = 1;
    root.localPos = {spec.rootPos[0], spec.rootPos[1], spec.rootPos[2]};
    root.localRot = {spec.rootRot[0], spec.rootRot[1], spec.rootRot[2], spec.rootRot[3]};
    tip.localPos = {spec.tipPos[0], spec.tipPos[1], spec.tipPos[2]};
    tip.localRot = {spec.tipRot[0], spec.tipRot[1], spec.tipRot[2], spec.tipRot[3]};
    chain.bones = {root, tip};
    chain.segLengths = {std::sqrt(spec.tipPos[0] * spec.tipPos[0] + spec.tipPos[1] * spec.tipPos[1] + spec.tipPos[2] * spec.tipPos[2])};
    return chain;
}

void AxisAngle(double axisX, double axisY, double axisZ, double angle, double (&out)[3][3]) {
    const double length = std::sqrt(axisX * axisX + axisY * axisY + axisZ * axisZ);
    axisX /= length;
    axisY /= length;
    axisZ /= length;
    const double cosine = std::cos(angle), sine = std::sin(angle), rest = 1.0 - cosine;
    out[0][0] = rest * axisX * axisX + cosine;
    out[0][1] = rest * axisX * axisY - sine * axisZ;
    out[0][2] = rest * axisX * axisZ + sine * axisY;
    out[1][0] = rest * axisX * axisY + sine * axisZ;
    out[1][1] = rest * axisY * axisY + cosine;
    out[1][2] = rest * axisY * axisZ - sine * axisX;
    out[2][0] = rest * axisX * axisZ - sine * axisY;
    out[2][1] = rest * axisY * axisZ + sine * axisX;
    out[2][2] = rest * axisZ * axisZ + cosine;
}

Mat34V MatrixOf(const double (&basis)[3][3], double posX, double posY, double posZ) {
    Mat34V out{};
    for (int row = 0; row < 3; ++row) {
        out.col0[row] = static_cast<float>(basis[row][0]);
        out.col1[row] = static_cast<float>(basis[row][1]);
        out.col2[row] = static_cast<float>(basis[row][2]);
    }
    out.col3[0] = static_cast<float>(posX);
    out.col3[1] = static_cast<float>(posY);
    out.col3[2] = static_cast<float>(posZ);
    return out;
}

struct Scene {
    double startX, startY, startZ;
    double walkSpeed;     // metres per second along the heading
    double teleportAt;    // seconds; < 0: none
    double teleportX, teleportY;
    bool rebase;          // false: the solver gets the world matrix of the entity as before the fix
    double swayMm = 0.0;  // the parent bone also sways in position by this many millimetres (0.3 and 0.5 Hz), as the body of a ped does at idle
    int holdFrames = 0;   // > 0: the pose of the parent only changes every this many frames (the game updates the skeleton in steps)
};

// The first segment of the chain as a unit vector in the frame of its parent bone (a swaying parent: idle breathing), one per frame after the first second.
// `collided`: set when the chain was pushed by a sphere around its root (the sphere is placed with the same entity matrix the solver gets, as the ped update does).
std::vector<double> RunScene(const Spec& spec, bool isEar, const Scene& scene, double seconds, bool* collided = nullptr) {
    std::vector<PhysBoneChain> chains(1, MakeChain(spec, isEar));
    ColliderCfg sphere;
    sphere.shape = 0;
    sphere.radius = 0.05f;
    sphere.pos = {chains[0].bones[0].localPos.coord_x + 0.04f, chains[0].bones[0].localPos.coord_y, chains[0].bones[0].localPos.coord_z};  // off the axis of the segment: it really bends the ribbon
    if (collided != nullptr) chains[0].collisionRadius = 0.01f;
    Vec3 origin{};
    bool originSet = false;
    const double heading = 60.0 * kPi / 180.0;
    double headingBasis[3][3];
    AxisAngle(0, 0, 1, heading, headingBasis);
    const int frames = static_cast<int>(kRate * seconds);
    const float stepSeconds = static_cast<float>(1.0 / kRate);
    std::vector<double> directions;
    for (int frame = 0; frame < frames; ++frame) {
        const double time = frame / kRate;
        const bool moved = scene.teleportAt >= 0.0 && time >= scene.teleportAt;
        const double travel = scene.walkSpeed * time;
        const double posX = (moved ? scene.teleportX : scene.startX) + travel * std::cos(heading);
        const double posY = (moved ? scene.teleportY : scene.startY) + travel * std::sin(heading);
        const Mat34V entityWorld = MatrixOf(headingBasis, posX, posY, scene.startZ);
        const Mat34V entity = scene.rebase ? RebaseToSimOrigin(origin, originSet, chains, entityWorld) : entityWorld;
        const double poseTime = (scene.holdFrames > 0 ? (frame / scene.holdFrames) * scene.holdFrames : frame) / kRate;  // the instant the parent pose was last updated
        double sway[3][3], tilt[3][3], parentBasis[3][3];
        AxisAngle(1, 0, 0, 0.2 * kPi / 180.0 * std::sin(2.0 * kPi * 0.3 * poseTime), sway);
        AxisAngle(0, 1, 0, 0.12 * kPi / 180.0 * std::sin(2.0 * kPi * 0.7 * poseTime + 1.0), tilt);
        for (int row = 0; row < 3; ++row)
            for (int col = 0; col < 3; ++col) parentBasis[row][col] = sway[row][0] * tilt[0][col] + sway[row][1] * tilt[1][col] + sway[row][2] * tilt[2][col];
        const Mat34V parent = MatrixOf(parentBasis, -0.075 + scene.swayMm * 1.0e-3 * std::sin(2.0 * kPi * 0.3 * poseTime), -0.0324 + scene.swayMm * 0.6e-3 * std::sin(2.0 * kPi * 0.5 * poseTime + 1.0), 0.40);
        Mat34V localMats[kMaxBonesPerChain]{}, objectMats[kMaxBonesPerChain]{};
        Quat quats[kMaxBonesPerChain]{};
        size_t count = 0;
        ColliderWorld placed{};
        const bool haveCollider = collided != nullptr && PlaceCollider(sphere, MulMat34(entity, parent), placed);
        ComputeChainMatrices(chains[0], entity, parent, stepSeconds, localMats, objectMats, quats, count, haveCollider ? &placed : nullptr, haveCollider ? 1u : 0u);
        if (haveCollider && chains[0].collidedLast) *collided = true;
        if (count < 2 || time < 1.0) continue;
        const double seg[3] = {static_cast<double>(objectMats[1].col3[0]) - objectMats[0].col3[0], static_cast<double>(objectMats[1].col3[1]) - objectMats[0].col3[1],
                               static_cast<double>(objectMats[1].col3[2]) - objectMats[0].col3[2]};
        double inParent[3];
        for (int col = 0; col < 3; ++col) inParent[col] = parentBasis[0][col] * seg[0] + parentBasis[1][col] * seg[1] + parentBasis[2][col] * seg[2];
        const double length = std::sqrt(inParent[0] * inParent[0] + inParent[1] * inParent[1] + inParent[2] * inParent[2]);
        if (!(length > 0.0) || !std::isfinite(length)) {
            directions.push_back(NAN);
            directions.push_back(NAN);
            directions.push_back(NAN);
            continue;
        }
        for (int col = 0; col < 3; ++col) directions.push_back(inParent[col] / length);
    }
    return directions;
}

double AngleBetween(const std::vector<double>& left, const std::vector<double>& right, size_t frame) {
    double dot = left[frame * 3] * right[frame * 3] + left[frame * 3 + 1] * right[frame * 3 + 1] + left[frame * 3 + 2] * right[frame * 3 + 2];
    dot = (std::min)(1.0, (std::max)(-1.0, dot));
    return std::acos(dot) * 180.0 / kPi;
}

// the largest angle between the same frame of two runs (degrees); NaN anywhere gives a huge number
double WorstDifference(const std::vector<double>& left, const std::vector<double>& right) {
    if (left.empty() || left.size() != right.size()) return 1e9;  // two runs that do not have the same frames are not the same chain
    double worst = 0.0;
    const size_t total = (std::min)(left.size(), right.size()) / 3;
    for (size_t frame = 0; frame < total; ++frame) {
        const double angle = AngleBetween(left, right, frame);
        if (!std::isfinite(angle)) return 1e9;
        worst = (std::max)(worst, angle);
    }
    return worst;
}

// the largest angle between two consecutive frames of one run (degrees) from `first` on
double WorstStep(const std::vector<double>& run, size_t first) {
    double worst = 0.0;
    const size_t total = run.size() / 3;
    for (size_t frame = first + 1; frame < total; ++frame) {
        double dot = run[frame * 3] * run[(frame - 1) * 3] + run[frame * 3 + 1] * run[(frame - 1) * 3 + 1] + run[frame * 3 + 2] * run[(frame - 1) * 3 + 2];
        dot = (std::min)(1.0, (std::max)(-1.0, dot));
        const double step = std::acos(dot) * 180.0 / kPi;
        if (!std::isfinite(step)) return 1e9;
        worst = (std::max)(worst, step);
    }
    return worst;
}

// how far the chain swings: the rms angle (degrees) between each frame and the mean direction of the run
double SwingDegrees(const std::vector<double>& run) {
    const size_t total = run.size() / 3;
    if (total == 0) return 1e9;
    double mean[3] = {0, 0, 0};
    for (size_t frame = 0; frame < total; ++frame)
        for (int axis = 0; axis < 3; ++axis) mean[axis] += run[frame * 3 + axis] / static_cast<double>(total);
    double sum = 0.0;
    for (size_t frame = 0; frame < total; ++frame) {
        double diff[3];
        for (int axis = 0; axis < 3; ++axis) diff[axis] = run[frame * 3 + axis] - mean[axis];
        sum += diff[0] * diff[0] + diff[1] * diff[1] + diff[2] * diff[2];
    }
    return std::sqrt(sum / static_cast<double>(total)) * 180.0 / kPi;
}

// how far each frame is from the straight line between its neighbours (degrees, rms): smooth motion has almost none, the jumps of a coarse grid have a lot
double RoughnessRms(const std::vector<double>& run) {
    const size_t total = run.size() / 3;
    double sum = 0.0;
    size_t used = 0;
    for (size_t frame = 1; frame + 1 < total; ++frame) {
        double second[3];
        for (int axis = 0; axis < 3; ++axis) second[axis] = run[(frame + 1) * 3 + axis] - 2.0 * run[frame * 3 + axis] + run[(frame - 1) * 3 + axis];
        const double value = std::sqrt(second[0] * second[0] + second[1] * second[1] + second[2] * second[2]) * 180.0 / kPi;
        sum += value * value;
        ++used;
    }
    return used > 0 ? std::sqrt(sum / static_cast<double>(used)) : 1e9;
}

constexpr double kAirportX = -1336.0, kAirportY = -3044.0, kAirportZ = 13.94;

}  // namespace

int main() {
    // --- the origin itself ---
    {
        std::vector<PhysBoneChain> chains(1, MakeChain(kShoeRibbon, false));
        Vec3 origin{};
        bool originSet = false;
        double basis[3][3];
        AxisAngle(0, 0, 1, 0.5, basis);
        Mat34V entity = MatrixOf(basis, kAirportX, kAirportY, kAirportZ);
        Mat34V relative = RebaseToSimOrigin(origin, originSet, chains, entity);
        Check(originSet && origin.coord_x == entity.col3[0] && origin.coord_y == entity.col3[1] && origin.coord_z == entity.col3[2], "the first call puts the origin where the ped stands");
        Check(relative.col3[0] == 0.0f && relative.col3[1] == 0.0f && relative.col3[2] == 0.0f, "the entity is at the origin of its own frame at first");
        Check(relative.col0[0] == entity.col0[0] && relative.col1[1] == entity.col1[1] && relative.col2[2] == entity.col2[2], "the rotation of the entity is not touched");

        {  // a corrupt position: the matrix comes back untouched and the origin stays where it was
            Mat34V corrupt = entity;
            corrupt.col3[1] = std::nanf("");
            const Vec3 before = origin;
            const Mat34V back = RebaseToSimOrigin(origin, originSet, chains, corrupt);
            Check(std::isnan(back.col3[1]) && origin.coord_x == before.coord_x && origin.coord_y == before.coord_y && origin.coord_z == before.coord_z, "a corrupt position does not move the origin");
            Vec3 fresh{};
            bool freshSet = false;
            RebaseToSimOrigin(fresh, freshSet, chains, corrupt);
            Check(!freshSet, "a corrupt first position does not become the origin");
        }
        entity.col3[0] += 20.0f;
        relative = RebaseToSimOrigin(origin, originSet, chains, entity);
        Check(std::fabs(relative.col3[0] - 20.0f) < 1e-3f && origin.coord_x == kAirportX, "a ped 20 m away keeps the origin and is 20 m from it");

        chains[0].worldPos = {{1.0f, 2.0f, 3.0f}, {1.5f, 2.5f, 3.5f}};
        chains[0].prevWorldPos = {{1.1f, 2.1f, 3.1f}, {1.6f, 2.6f, 3.6f}};
        chains[0].prevPosePos = {{0.9f, 1.9f, 2.9f}, {1.4f, 2.4f, 3.4f}};
        chains[0].lastFramePose = {{1.2f, 2.2f, 3.2f}, {1.7f, 2.7f, 3.7f}};
        chains[0].curStepOffset = {{0.0f, 0.0f, 0.0f}, {0.0064f, 0.0f, 0.0f}};
        chains[0].prevStepOffset = chains[0].curStepOffset;
        chains[0].prevEntWorldPos = {4.0f, 5.0f, 6.0f};
        chains[0].prevRootWorldPos = {7.0f, 8.0f, 9.0f};
        chains[0].lastFrameEnt = {10.0f, 11.0f, 12.0f};
        const PhysBoneChain before = chains[0];
        const Vec3 oldOrigin = origin;
        entity.col3[0] += 30.0f;  // (50, -40, 5) m from the origin now (about 64 m): past the 32 m limit
        entity.col3[1] -= 40.0f;
        entity.col3[2] += 5.0f;
        relative = RebaseToSimOrigin(origin, originSet, chains, entity);
        Check(std::fabs(relative.col3[0]) < 1e-3f && std::fabs(relative.col3[1]) < 1e-3f && std::fabs(relative.col3[2]) < 1e-3f, "past the limit the origin moves to the ped");
        const Vec3 moved = VecSub(oldOrigin, origin);  // what each point of the state gained
        bool kept = true;
        // every field is exactly its old value plus what the origin moved: 10 micrometres, a small part of a segment of 6.5 mm (the horizontal and the vertical shift are both there)
        auto sameWorld = [&](const Vec3& after, const Vec3& prior) { return VecLen(VecSub(after, VecAdd(prior, moved))) < 1.0e-5f; };
        for (size_t node = 0; node < 2; ++node) {
            kept = kept && sameWorld(chains[0].worldPos[node], before.worldPos[node]) && sameWorld(chains[0].prevWorldPos[node], before.prevWorldPos[node]) &&
                   sameWorld(chains[0].prevPosePos[node], before.prevPosePos[node]) && sameWorld(chains[0].lastFramePose[node], before.lastFramePose[node]);
        }
        kept = kept && sameWorld(chains[0].prevEntWorldPos, before.prevEntWorldPos) && sameWorld(chains[0].prevRootWorldPos, before.prevRootWorldPos) &&
               sameWorld(chains[0].lastFrameEnt, before.lastFrameEnt);
        Check(kept, "the rebase keeps every point of the state where it was in the world (all seven fields)");
        Check(VecLen(VecSub(chains[0].curStepOffset[1], before.curStepOffset[1])) == 0.0f && VecLen(VecSub(chains[0].prevStepOffset[1], before.prevStepOffset[1])) == 0.0f,
              "the offsets of the nodes to the root do not depend on the origin");
        Check(VecLen(moved) > 49.0f, "the shift of the state is the distance the origin moved");
    }

    // --- a ped that stands still: the same chain near the origin and at the airport ---
    for (const auto& item : {std::make_pair(&kShoeRibbon, false), std::make_pair(&kHeadRibbon, false), std::make_pair(&kEar, true)}) {
        const Scene origin{0.0, 0.0, 10.0, 0.0, -1.0, 0.0, 0.0, true};
        const Scene airport{kAirportX, kAirportY, kAirportZ, 0.0, -1.0, 0.0, 0.0, true};
        const Scene airportOld{kAirportX, kAirportY, kAirportZ, 0.0, -1.0, 0.0, 0.0, false};
        const std::vector<double> nearRun = RunScene(*item.first, item.second, origin, 20.0);
        const std::vector<double> farRun = RunScene(*item.first, item.second, airport, 20.0);
        const std::vector<double> oldRun = RunScene(*item.first, item.second, airportOld, 20.0);
        char text[160];
        std::snprintf(text, sizeof(text), "%s standing: the airport and the origin give the same chain (within 0.01 degrees)", item.first->name);
        Check(WorstDifference(nearRun, farRun) < 0.01, text);
        std::snprintf(text, sizeof(text), "%s standing at the airport: the motion is smooth (roughness below 0.01 degrees)", item.first->name);
        Check(RoughnessRms(farRun) < 0.01, text);
        if (!item.second) {  // the ribbons: the coarse grid of the old way is what shook them
            std::snprintf(text, sizeof(text), "%s: without the rebase the airport was rough (the bug: roughness above 0.05 degrees)", item.first->name);
            Check(RoughnessRms(oldRun) > 0.05, text);
        }
    }

    // --- a ped that runs across several rebases ---
    {
        const Scene origin{0.0, 0.0, 10.0, 4.0, -1.0, 0.0, 0.0, true};
        const Scene airport{kAirportX, kAirportY, kAirportZ, 4.0, -1.0, 0.0, 0.0, true};
        const std::vector<double> nearRun = RunScene(kHeadRibbon, false, origin, 20.0);  // 80 m: two rebases
        const std::vector<double> farRun = RunScene(kHeadRibbon, false, airport, 20.0);
        Check(nearRun.size() / 3 > 2500 && farRun.size() / 3 > 2500, "running 80 m produced the whole trace");
        Check(WorstStep(nearRun, 0) < 0.2 && WorstStep(farRun, 0) < 0.2, "running 80 m (two rebases): no jump of the chain from one frame to the next");
        Check(WorstDifference(nearRun, farRun) < 0.2, "running 80 m: the airport and the origin agree within 0.2 degrees (the grid of the position that the game hands over is what is left)");
    }

    // --- a teleport of 6.8 km in the middle of the run ---
    {
        const Scene teleport{kAirportX, kAirportY, kAirportZ, 0.0, 8.0, 1800.0, 3000.0, true};
        const std::vector<double> run = RunScene(kShoeRibbon, false, teleport, 16.0);
        bool finite = true;
        for (double value : run) finite = finite && std::isfinite(value);
        Check(finite, "a teleport of 6.8 km leaves the chain finite");
        const size_t afterSettle = static_cast<size_t>((8.0 + 1.5 - 1.0) * kRate);  // the run skips its first second
        Check(run.size() / 3 > afterSettle + 10 && WorstStep(run, afterSettle) < 0.1, "after the teleport the chain settles (no jump from 1.5 s on)");
    }

    // --- a sphere around the root of the ribbon: it pushes the chain the same way at the airport and at the origin ---
    {
        const Scene origin{0.0, 0.0, 10.0, 0.0, -1.0, 0.0, 0.0, true};
        const Scene airport{kAirportX, kAirportY, kAirportZ, 0.0, -1.0, 0.0, 0.0, true};
        bool touchedNear = false, touchedFar = false;
        const std::vector<double> nearRun = RunScene(kHeadRibbon, false, origin, 8.0, &touchedNear);
        const std::vector<double> farRun = RunScene(kHeadRibbon, false, airport, 8.0, &touchedFar);
        const std::vector<double> freeRun = RunScene(kHeadRibbon, false, origin, 8.0);
        Check(touchedNear && touchedFar, "the collider touches the ribbon at the origin and at the airport");
        Check(nearRun.size() / 3 > 900 && farRun.size() / 3 > 900 && WorstDifference(nearRun, farRun) < 0.01, "a collider pushes the ribbon the same way at the airport and at the origin (within 0.01 degrees)");
        Check(WorstDifference(nearRun, freeRun) > 0.5, "the collider really deflects the ribbon");
        const Scene originRun{0.0, 0.0, 10.0, 4.0, -1.0, 0.0, 0.0, true};  // running 48 m: the sphere is placed again after a rebase, with an entity that is not at the origin of its frame
        const Scene airportRun{kAirportX, kAirportY, kAirportZ, 4.0, -1.0, 0.0, 0.0, true};
        bool touchedNearRun = false, touchedFarRun = false;
        const std::vector<double> nearWalk = RunScene(kHeadRibbon, false, originRun, 12.0, &touchedNearRun);
        const std::vector<double> farWalk = RunScene(kHeadRibbon, false, airportRun, 12.0, &touchedFarRun);
        Check(touchedNearRun && touchedFarRun && nearWalk.size() / 3 > 1500 && WorstDifference(nearWalk, farWalk) < 0.2, "a collider across a rebase: the airport and the origin agree within 0.2 degrees");
    }

    // --- very short chains: what is drawn is smoothed (CS-25), longer chains are not touched ---
    {
        // golden values taken with the solver BEFORE CS-25: with `draw_smoothing_ms = 0` a chain of 68 mm comes out exactly the same
        const Scene airport{kAirportX, kAirportY, kAirportZ, 0.0, -1.0, 0.0, 0.0, true};
        g_cfg.drawSmoothSeconds = 0.0f;
        const std::vector<double> ear = RunScene(kEar, true, airport, 20.0);
        const size_t sampled[3] = {100, 1000, 2500};
        const double golden[3][3] = {{0.294255016, 0.344604734, 0.891437919}, {0.294221506, 0.344769844, 0.891385136}, {0.292766255, 0.344251807, 0.892064243}};
        bool same = ear.size() / 3 > 2500;
        for (int pick = 0; same && pick < 3; ++pick)
            for (int axis = 0; axis < 3; ++axis) same = same && std::fabs(ear[sampled[pick] * 3 + axis] - golden[pick][axis]) < 1.0e-6;
        Check(same && std::fabs(SwingDegrees(ear) - 0.053533) < 1.0e-5, "with draw_smoothing_ms = 0 a chain of 68 mm comes out as it did before the smoothing (golden values)");
        Scene earSlow = airport;
        earSlow.swayMm = 8.0;
        Scene earSteps = earSlow;
        earSteps.holdFrames = 4;
        const std::vector<double> earSlowOff = RunScene(kEar, true, earSlow, 20.0);
        Check(SwingDegrees(earSlowOff) > 0.9 * 0.472346 && SwingDegrees(earSlowOff) < 1.1 * 0.472346, "the switched off smoothing leaves the swing of the ear where it was (golden value)");
        g_cfg.drawSmoothSeconds = 0.03f;  // the default: every chain is drawn through the smoothing of 30 ms
        const std::vector<double> earSlowRun = RunScene(kEar, true, earSlow, 20.0);
        const std::vector<double> earStepRun = RunScene(kEar, true, earSteps, 20.0);
        Check(SwingDegrees(earSlowRun) > 0.95 * 0.472346 && SwingDegrees(earSlowRun) < 1.05 * 0.472346, "an ear of 68 mm keeps its slow swing with the smoothing of 30 ms for every chain (95% to 105% of before)");
        Check(RoughnessRms(earStepRun) < 0.2 * 0.055495, "and a pose that changes in steps makes it buzz five times less (roughness below a fifth of before)");

        // the parent sways 8 mm: the slow swing stays (within 5% of what it was), and a pose that only changes every 4 frames no longer makes the ribbon buzz
        Scene slow = airport;
        slow.swayMm = 8.0;
        Scene steps = slow;
        steps.holdFrames = 4;
        const double oldSwing[2] = {1.370869, 4.150580};  // shoe ribbon and head ribbon before the smoothing
        const double oldBuzz[2] = {0.368457, 0.472479};   // the roughness (degrees) of the same ribbons with the pose in steps
        const Spec* ribbons[2] = {&kShoeRibbon, &kHeadRibbon};
        for (int pick = 0; pick < 2; ++pick) {
            const std::vector<double> slowRun = RunScene(*ribbons[pick], false, slow, 20.0);
            const std::vector<double> stepRun = RunScene(*ribbons[pick], false, steps, 20.0);
            char text[160];
            std::snprintf(text, sizeof(text), "%s: the slow swing stays after the smoothing (95%% to 105%% of before)", ribbons[pick]->name);
            Check(SwingDegrees(slowRun) > 0.95 * oldSwing[pick] && SwingDegrees(slowRun) < 1.05 * oldSwing[pick], text);
            std::snprintf(text, sizeof(text), "%s: a pose that changes in steps no longer makes it buzz (roughness below a tenth of before)", ribbons[pick]->name);
            Check(RoughnessRms(stepRun) < 0.1 * oldBuzz[pick], text);
        }

        // the smoothing works in the frame of the parent: a body that turns fast carries the ribbon with it, with no lag
        PhysBoneChain chain = MakeChain(kShoeRibbon, false);
        Vec3 drawn[2];
        double worstLag = 0.0;
        for (int frame = 0; frame < 120; ++frame) {
            const double yaw = frame * 0.03;  // 1.7 degrees per frame: a quick turn of the whole body
            double basis[3][3];
            AxisAngle(0, 0, 1, yaw, basis);
            const Mat34V turned = MatrixOf(basis, 0, 0, 0);
            const Quat parentRot = Mat34ToQuat(turned);
            const Vec3 offset = QuatRotateVec(parentRot, Vec3{0.0f, 0.0064657f, 0.0f});
            drawn[0] = Vec3{0.0f, 0.0f, 0.0f};
            drawn[1] = offset;
            SmoothShortChainOffsets(chain, drawn, 2, parentRot, static_cast<float>(1.0 / kRate));
            worstLag = (std::max)(worstLag, static_cast<double>(VecLen(VecSub(drawn[1], offset))));
        }
        Check(worstLag < 1.0e-7, "a turn of the body is not smoothed (the offsets are smoothed in the frame of the parent)");

        // a chain that is not short is left alone, bit by bit, and its state is cleared
        g_cfg.drawSmoothSeconds = 0.0f;
        PhysBoneChain longChain = MakeChain(kEar, true);
        longChain.smoothReady = true;
        Vec3 before[2] = {Vec3{0.1f, 0.2f, 0.3f}, Vec3{0.17f, 0.21f, 0.33f}};
        Vec3 after[2] = {before[0], before[1]};
        SmoothShortChainOffsets(longChain, after, 2, Quat{0.0f, 0.0f, 0.0f, 1.0f}, 0.007f);
        Check(std::memcmp(before, after, sizeof(before)) == 0 && !longChain.smoothReady, "a chain of 68 mm is not touched when draw_smoothing_ms is 0");
        g_cfg.drawSmoothSeconds = 0.03f;

        // draw_smoothing_ms = 0 is a real switch: a SHORT chain (6.5 mm, the one that motivated the smoothing) comes out untouched too, bit by bit
        g_cfg.drawSmoothSeconds = 0.0f;
        PhysBoneChain shortChain = MakeChain(kShoeRibbon, false);
        shortChain.smoothReady = true;
        Vec3 shortBefore[2] = {Vec3{0.1f, 0.2f, 0.3f}, Vec3{0.1f, 0.2064657f, 0.3f}};
        Vec3 shortAfter[2] = {shortBefore[0], shortBefore[1]};
        const bool shortTouched = SmoothShortChainOffsets(shortChain, shortAfter, 2, Quat{0.0f, 0.0f, 0.0f, 1.0f}, 0.007f);
        Check(!shortTouched && std::memcmp(shortBefore, shortAfter, sizeof(shortBefore)) == 0 && !shortChain.smoothReady,
              "a short chain (6.5 mm) is not touched either when draw_smoothing_ms is 0 (the switch is real)");
        g_cfg.drawSmoothSeconds = 0.03f;

        // a nan time or a negative limit of the ini does not poison the two stages
        {
            const Quat none{0.0f, 0.0f, 0.0f, 1.0f};
            PhysBoneChain poisoned = MakeChain(kShoeRibbon, false);
            Vec3 pointsA[2] = {Vec3{0, 0, 0}, Vec3{0.0f, 0.0064657f, 0.0f}};
            SmoothShortChainOffsets(poisoned, pointsA, 2, none, 0.007f);
            Vec3 pointsB[2] = {Vec3{0, 0, 0}, Vec3{0.0064657f, 0.0f, 0.0f}};
            SmoothShortChainOffsets(poisoned, pointsB, 2, none, std::numeric_limits<float>::quiet_NaN());
            const float savedLimit = g_cfg.maxDeltaTime;
            g_cfg.maxDeltaTime = -1.0f;
            Vec3 pointsC[2] = {Vec3{0, 0, 0}, Vec3{0.0064657f, 0.0f, 0.0f}};
            SmoothShortChainOffsets(poisoned, pointsC, 2, none, 0.007f);
            g_cfg.maxDeltaTime = savedLimit;
            Check(std::isfinite(pointsB[1].coord_x) && std::isfinite(pointsC[1].coord_x) && std::isfinite(poisoned.smoothFirst[1].coord_x) && std::isfinite(poisoned.smoothSecond[1].coord_x) &&
                      pointsC[1].coord_x >= 0.0f && pointsC[1].coord_x <= 0.0064657f + 1.0e-6f,
                  "a nan time or a negative limit does not poison the stages");
        }

        // the drawn chain stays out of a collider that moves with ANOTHER bone (a thigh under a skirt): the smoothing lags behind it, so in contact the drawn chain goes back to the simulated one, which
        // already solved the collider and the cone limit (it leaves a bone inside a collider rather than bend it past its limit)
        {
            std::vector<double> depthRun[2], angleRun[2];
            const float floors[2] = {0.0f, 0.03f};
            for (int pick = 0; pick < 2; ++pick) {
                g_cfg.drawSmoothSeconds = floors[pick];
                PhysBoneChain pushed = MakeChain(kShoeRibbon, false);
                pushed.collisionRadius = 0.01f;
                const double basis[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
                const Mat34V still = MatrixOf(basis, 0, 0, 0);
                const Mat34V parentMat = MatrixOf(basis, -0.075, -0.0324, 0.40);
                const Quat parentQuat = Mat34ToQuat(parentMat);
                Vec3 rootAt{}, axis{0.0f, 1.0f, 0.0f};
                for (int frame = 0; frame < static_cast<int>(kRate * 4.0); ++frame) {
                    const double time = frame / kRate;
                    Mat34V localMats[kMaxBonesPerChain]{}, objectMats[kMaxBonesPerChain]{};
                    Quat quats[kMaxBonesPerChain]{};
                    size_t count = 0;
                    ColliderCfg sphereCfg;
                    sphereCfg.shape = 0;
                    sphereCfg.radius = 0.05f;
                    ColliderWorld sphereWorld{};  // placed as the plugin does: both ends of a sphere are its centre
                    const double reach = 0.075 + 0.02 * std::sin(6.283185307179586 * 1.4 * time);  // 1.4 Hz, the cadence of a run
                    sphereCfg.pos = {rootAt.coord_x + axis.coord_x * static_cast<float>(reach), rootAt.coord_y + axis.coord_y * static_cast<float>(reach), rootAt.coord_z + axis.coord_z * static_cast<float>(reach)};
                    PlaceCollider(sphereCfg, still, sphereWorld);
                    ComputeChainMatrices(pushed, still, parentMat, static_cast<float>(1.0 / kRate), localMats, objectMats, quats, count, frame > 0 ? &sphereWorld : nullptr, frame > 0 ? 1u : 0u);
                    if (count < 2) continue;
                    rootAt = Vec3{objectMats[0].col3[0], objectMats[0].col3[1], objectMats[0].col3[2]};
                    if (time < 1.0) continue;
                    const Vec3 tipAt{objectMats[1].col3[0], objectMats[1].col3[1], objectMats[1].col3[2]};
                    depthRun[pick].push_back(0.05 + 0.01 - VecLen(VecSub(tipAt, sphereWorld.pointA)));  // how far the drawn tip is inside the shell of sphere and ball
                    // the angle of the drawn segment from the axis of the cone limit (the frame of the parent is the identity rotated by the parent matrix)
                    const Vec3 segment = VecNorm(VecSub(tipAt, rootAt));
                    const Quat restRot = QuatNorm(QuatMul(parentQuat, pushed.bones[0].localRot));
                    const Vec3 limitAxis = VecNorm(QuatRotateVec(restRot, pushed.bones[0].limitAxisLocal));
                    angleRun[pick].push_back(std::acos((std::max)(-1.0f, (std::min)(1.0f, VecDot(segment, limitAxis)))) * 180.0 / 3.14159265358979);
                }
            }
            g_cfg.drawSmoothSeconds = 0.03f;
            const bool sampled = depthRun[0].size() > 300 && depthRun[0].size() == depthRun[1].size();
            double worstExcess = -1.0e9, worstAngle[2] = {0.0, 0.0};
            bool finite = true;
            for (size_t frame = 0; sampled && frame < depthRun[0].size(); ++frame) {
                finite = finite && std::isfinite(depthRun[0][frame]) && std::isfinite(depthRun[1][frame]) && std::isfinite(angleRun[0][frame]) && std::isfinite(angleRun[1][frame]);
                worstExcess = (std::max)(worstExcess, depthRun[1][frame] - depthRun[0][frame]);
                worstAngle[0] = (std::max)(worstAngle[0], angleRun[0][frame]);
                worstAngle[1] = (std::max)(worstAngle[1], angleRun[1][frame]);
            }
            Check(sampled && finite, "the collider scene produced the same number of finite samples with and without the smoothing");
            Check(worstExcess <= 0.0005, "the drawn chain stays out of a collider that moves with another bone, smoothing on");  // without the push the smoothed tip sank 1.2 mm deeper than the simulated one
            Check(worstAngle[1] <= worstAngle[0] + 0.1, "the drawn chain never bends past the cone limit that the simulation keeps, a collider or not");
        }

        // a chain that starts again forgets the contact of the one before
        {
            PhysBoneChain restarted = MakeChain(kShoeRibbon, false);
            const double basis[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
            const Mat34V still = MatrixOf(basis, 0, 0, 0);
            const Mat34V parentMat = MatrixOf(basis, -0.075, -0.0324, 0.40);
            Mat34V localMats[kMaxBonesPerChain]{}, objectMats[kMaxBonesPerChain]{};
            Quat quats[kMaxBonesPerChain]{};
            size_t count = 0;
            restarted.contactWeight = 1.0f;
            restarted.collidedLast = true;
            restarted.initialized = false;
            ComputeChainMatrices(restarted, still, parentMat, static_cast<float>(1.0 / kRate), localMats, objectMats, quats, count, nullptr, 0u);
            Check(restarted.contactWeight == 0.0f && !restarted.collidedLast, "a chain that starts again forgets the contact");
        }

        // the smoothing averages poses that respect their cones, and an average of cones is not a cone: the cone of every joint of a chain of three bones is held again (no contact at all)
        {
            double worstOver[2] = {0.0, 0.0};
            int samples[2] = {0, 0};
            bool jointsFinite = true;
            const float floors[2] = {0.0f, 0.03f};
            for (int pick = 0; pick < 2; ++pick) {
                g_cfg.drawSmoothSeconds = floors[pick];
                PhysBoneChain coned;
                coned.name = "cone chain";
                coned.parentBoneTag = 63931;
                coned.pull = 0.2f;
                coned.spring = 0.0f;
                coned.stiffness = 0.0f;
                coned.immobile = 0.0f;
                coned.immobileType = 0;
                coned.limitType = 1;
                coned.maxAngleX = 80.0f;
                coned.maxAngleZ = 80.0f;
                coned.isAnimated = 0;
                BoneNodeCfg nodeRoot, nodeMid, nodeTip;
                nodeRoot.maxAngleDeg = 80.0f;
                nodeMid.maxAngleDeg = 20.0f;
                nodeTip.maxAngleDeg = 20.0f;
                nodeRoot.joints = nodeMid.joints = nodeTip.joints = 2;
                nodeRoot.localPos = {0.0f, 0.0f, 0.0f};
                nodeMid.localPos = {0.0f, 0.03f, 0.0f};
                nodeTip.localPos = {0.0f, 0.04f, 0.0f};
                nodeRoot.localRot = nodeMid.localRot = nodeTip.localRot = {0.0f, 0.0f, 0.0f, 1.0f};
                coned.bones = {nodeRoot, nodeMid, nodeTip};
                coned.segLengths = {0.03f, 0.04f};
                const double basis[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
                const Mat34V still = MatrixOf(basis, 0, 0, 0);
                for (int frame = 0; frame < 40; ++frame) {
                    // the parent runs sideways and then turns: 30 mm a frame at 60 frames per second, then another way
                    const double shiftX = frame < 12 ? 0.03 * frame : 0.36 - 0.015 * (frame - 12);
                    const double shiftY = frame < 12 ? 0.015 * frame : 0.18 + 0.03 * (frame - 12);
                    const Mat34V parentMat = MatrixOf(basis, shiftX, shiftY, 0.40);
                    Mat34V localMats[kMaxBonesPerChain]{}, objectMats[kMaxBonesPerChain]{};
                    Quat quats[kMaxBonesPerChain]{};
                    size_t count = 0;
                    ComputeChainMatrices(coned, still, parentMat, 1.0f / 60.0f, localMats, objectMats, quats, count, nullptr, 0u);
                    if (count < 3 || frame < 3) continue;
                    const Vec3 rootAt{objectMats[0].col3[0], objectMats[0].col3[1], objectMats[0].col3[2]};
                    const Vec3 midAt{objectMats[1].col3[0], objectMats[1].col3[1], objectMats[1].col3[2]};
                    const Vec3 tipAt{objectMats[2].col3[0], objectMats[2].col3[1], objectMats[2].col3[2]};
                    const Vec3 rawFirst = VecSub(midAt, rootAt), rawSecond = VecSub(tipAt, midAt);
                    if (!std::isfinite(VecLen(rawFirst)) || !std::isfinite(VecLen(rawSecond)) || VecLen(rawFirst) <= 1.0e-7f || VecLen(rawSecond) <= 1.0e-7f) {  // a sample with no direction counts as a failure, it is never a zero angle
                        jointsFinite = false;
                        continue;
                    }
                    const Vec3 first = VecNorm(rawFirst), second = VecNorm(rawSecond);  // the axis of the second joint is the first segment (identity rest rotations, rest along +Y)
                    const float jointCosine = VecDot(first, second);
                    if (!std::isfinite(jointCosine)) {
                        jointsFinite = false;
                        continue;
                    }
                    const double joint = std::acos((std::max)(-1.0f, (std::min)(1.0f, jointCosine))) * 180.0 / 3.14159265358979;
                    jointsFinite = jointsFinite && std::isfinite(joint);
                    ++samples[pick];
                    worstOver[pick] = (std::max)(worstOver[pick], joint - 20.0);
                }
            }
            g_cfg.drawSmoothSeconds = 0.03f;
            Check(samples[0] == 37 && samples[1] == 37 && jointsFinite, "both runs of the three bones chain gave all their finite samples");
            Check(worstOver[1] <= 0.1 && worstOver[1] <= worstOver[0] + 0.1, "the second joint of a smoothed chain of three bones stays inside its cone like the simulated one");

            // the projection itself: inside the cone it changes nothing, and an direction opposite or almost opposite to the axis (no tangent, or one made of rounding) still ends on the cone
            const Vec3 axis = VecNorm(Vec3{60.0f, 80.0f, 10.0f});  // the axis of the near opposite direction below: with another rounding of the axis the old formula passes too
            const float cone = 20.0f * (3.14159265f / 180.0f);
            const Vec3 inside = VecNorm(Vec3{0.597022295f, 0.80f, 0.099503711f});
            const Vec3 keep = ClampDrawnConeDirection(inside, axis, cone);
            const Vec3 near180 = ClampDrawnConeDirection(Vec3{-0.597022414f, -0.796029866f, -0.099502631f}, axis, cone);
            const Vec3 exact180 = ClampDrawnConeDirection(VecScale(axis, -1.0f), axis, cone);
            const double keptAngle = std::acos((std::max)(-1.0f, (std::min)(1.0f, VecDot(keep, VecNorm(inside))))) * 180.0 / 3.14159265358979;
            const double nearAngle = std::acos((std::max)(-1.0f, (std::min)(1.0f, VecDot(near180, axis)))) * 180.0 / 3.14159265358979;
            Check(keptAngle < 1.0e-3 && std::fabs(nearAngle - 20.0) <= 0.001 && VecLen(VecSub(exact180, axis)) < 1.0e-6f,
                  "the cone projection keeps what is inside and brings back what is opposite or almost opposite to the axis");
        }

        // a nan frame in the middle of the run never reaches the chain: every matrix stays finite and the next frame goes on as if the time had been zero
        {
            PhysBoneChain poisonedRun = MakeChain(kShoeRibbon, false);
            const double basis[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
            const Mat34V still = MatrixOf(basis, 0, 0, 0);
            const Mat34V parentMat = MatrixOf(basis, -0.075, -0.0324, 0.40);
            bool allFinite = true;
            for (int frame = 0; frame < 30; ++frame) {
                Mat34V localMats[kMaxBonesPerChain]{}, objectMats[kMaxBonesPerChain]{};
                Quat quats[kMaxBonesPerChain]{};
                size_t count = 0;
                const float frameTime = frame == 10 ? std::numeric_limits<float>::quiet_NaN() : (frame == 20 ? -0.5f : static_cast<float>(1.0 / kRate));
                ComputeChainMatrices(poisonedRun, still, parentMat, frameTime, localMats, objectMats, quats, count, nullptr, 0u);
                for (size_t idx = 0; idx < count; ++idx) allFinite = allFinite && std::isfinite(objectMats[idx].col3[0]) && std::isfinite(objectMats[idx].col3[1]) && std::isfinite(objectMats[idx].col3[2]);
                allFinite = allFinite && std::isfinite(poisonedRun.stepAccum);
            }
            Check(allFinite, "a nan or negative frame time in the middle of the run never reaches the chain");
        }

        // the same smoothing at any frame rate: a step of the offset, seen at 60 and at 144 frames per second, is the same after 0.2 s
        double reached[2];
        const double rates[2] = {60.0, 144.0};
        for (int pick = 0; pick < 2; ++pick) {
            PhysBoneChain probe = MakeChain(kShoeRibbon, false);
            const Quat none{0.0f, 0.0f, 0.0f, 1.0f};
            Vec3 first[2] = {Vec3{0, 0, 0}, Vec3{0.0f, 0.0064657f, 0.0f}};
            SmoothShortChainOffsets(probe, first, 2, none, 0.007f);
            Vec3 now[2];
            const int count = static_cast<int>(rates[pick] * 0.2);
            for (int frame = 0; frame < count; ++frame) {
                now[0] = Vec3{0, 0, 0};
                now[1] = Vec3{0.0064657f, 0.0f, 0.0f};  // the offset turns by a quarter of a turn
                SmoothShortChainOffsets(probe, now, 2, none, static_cast<float>(1.0 / rates[pick]));
            }
            reached[pick] = now[1].coord_x / 0.0064657;
        }
        Check(std::fabs(reached[0] - reached[1]) < 0.02 && reached[0] > 0.3 && reached[0] < 0.95, "the smoothing is the same at 60 and at 144 frames per second");
    }

    std::printf("%s: simulation origin (%d failures)\n", failures == 0 ? "OK" : "FAILED", failures);
    return failures == 0 ? 0 : 1;
}
