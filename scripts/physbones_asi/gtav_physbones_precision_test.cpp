// Offline test of the simulation origin of the PhysBones solver (RebaseToSimOrigin + ComputeChainMatrices of gtav_physbones_solver.hpp), shared with the Legacy.
// Enhanced, 30/12/2026: the ribbons of Sophina (two bones, the second 6.5 mm from the first) shook all the time at the airport (y -3044) and not near the map's origin.
// float32 steps are 0.24 mm there and the solver added the ped's world position to every point and subtracted the points again each frame: one step of the grid turns a segment of
// 6.5 mm by 2 degrees. The chains now simulate relative to a point near the ped. This test runs the REAL solver on representative ribbon and ear data (the bone_0/bone_1 geometry of ig_marnie in GTAVPhysBones.ini)
// with the ped standing, walking over several rebases and teleporting, near the origin and at the airport, and wants the same chain in both places.
// Run by enhanced/test_physbones_precision.py (the suite compiles it with Visual Studio's cl.exe: the solver includes windows.h) and prints PASS/FAIL lines.
#include <algorithm>
#include <cmath>
#include <cstdio>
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
        double sway[3][3], tilt[3][3], parentBasis[3][3];
        AxisAngle(1, 0, 0, 0.2 * kPi / 180.0 * std::sin(2.0 * kPi * 0.3 * time), sway);
        AxisAngle(0, 1, 0, 0.12 * kPi / 180.0 * std::sin(2.0 * kPi * 0.7 * time + 1.0), tilt);
        for (int row = 0; row < 3; ++row)
            for (int col = 0; col < 3; ++col) parentBasis[row][col] = sway[row][0] * tilt[0][col] + sway[row][1] * tilt[1][col] + sway[row][2] * tilt[2][col];
        const Mat34V parent = MatrixOf(parentBasis, -0.075, -0.0324, 0.40);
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

    std::printf("%s: simulation origin (%d failures)\n", failures == 0 ? "OK" : "FAILED", failures);
    return failures == 0 ? 0 : 1;
}
