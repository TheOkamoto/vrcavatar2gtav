#pragma once
/*
 * gtav_physbones_gizmos.hpp
 * =========================
 * In-game gizmos for the PhysBone colliders, like the ones Unity draws in its scene view: spheres, capsules and planes of
 * the colliders (green outside, blue inside, yellow plane) and the simulated bones of every chain that has colliders
 * (white, red while a collider is pushing it). Lines only, so the scale of the shapes is exact.
 */

#include "gtav_physbones_collision.hpp"

#include <cmath>

namespace gtav_physbones {

inline void DrawGizmoLine(Vec3 start, Vec3 finish, int red, int green, int blue) {
    g_shv.nativeInit(kNativeDrawLine);
    g_shv.nativePush64(PackArg(start.coord_x));
    g_shv.nativePush64(PackArg(start.coord_y));
    g_shv.nativePush64(PackArg(start.coord_z));
    g_shv.nativePush64(PackArg(finish.coord_x));
    g_shv.nativePush64(PackArg(finish.coord_y));
    g_shv.nativePush64(PackArg(finish.coord_z));
    g_shv.nativePush64(PackArg(red));
    g_shv.nativePush64(PackArg(green));
    g_shv.nativePush64(PackArg(blue));
    g_shv.nativePush64(PackArg(255));
    g_shv.nativeCall();
}

/** A circle of `radius` around `centre` in the plane spanned by the unit vectors `axisU` and `axisV`. */
inline void DrawGizmoRing(Vec3 centre, Vec3 axisU, Vec3 axisV, float radius, int segments, int red, int green, int blue) {
    if (!(radius > 0.0f) || segments < 3) return;
    Vec3 previous = VecAdd(centre, VecScale(axisU, radius));
    for (int step = 1; step <= segments; ++step) {
        const float angle = 6.2831853f * static_cast<float>(step) / static_cast<float>(segments);
        const Vec3 next = VecAdd(centre, VecAdd(VecScale(axisU, std::cos(angle) * radius), VecScale(axisV, std::sin(angle) * radius)));
        DrawGizmoLine(previous, next, red, green, blue);
        previous = next;
    }
}

/** Two unit vectors perpendicular to `axis` (and to each other). */
inline void GizmoBasis(Vec3 axis, Vec3& outU, Vec3& outV) {
    const Vec3 helper = std::fabs(axis.coord_z) < 0.9f ? Vec3{0.0f, 0.0f, 1.0f} : Vec3{1.0f, 0.0f, 0.0f};
    outU = VecNorm(Vec3{axis.coord_y * helper.coord_z - axis.coord_z * helper.coord_y,
                        axis.coord_z * helper.coord_x - axis.coord_x * helper.coord_z,
                        axis.coord_x * helper.coord_y - axis.coord_y * helper.coord_x});
    outV = Vec3{axis.coord_y * outU.coord_z - axis.coord_z * outU.coord_y,
                axis.coord_z * outU.coord_x - axis.coord_x * outU.coord_z,
                axis.coord_x * outU.coord_y - axis.coord_y * outU.coord_x};
}

inline void DrawGizmoSphere(Vec3 centre, float radius, int red, int green, int blue) {
    DrawGizmoRing(centre, {1.0f, 0.0f, 0.0f}, {0.0f, 1.0f, 0.0f}, radius, 20, red, green, blue);
    DrawGizmoRing(centre, {1.0f, 0.0f, 0.0f}, {0.0f, 0.0f, 1.0f}, radius, 20, red, green, blue);
    DrawGizmoRing(centre, {0.0f, 1.0f, 0.0f}, {0.0f, 0.0f, 1.0f}, radius, 20, red, green, blue);
}

inline void DrawGizmoCollider(const ColliderWorld& collider) {
    if (collider.shape == 2) {
        Vec3 axisU{}, axisV{};
        GizmoBasis(collider.pointB, axisU, axisV);
        const float half = 0.4f;
        const Vec3 corner[4] = {
            VecAdd(collider.pointA, VecAdd(VecScale(axisU, half), VecScale(axisV, half))),
            VecAdd(collider.pointA, VecAdd(VecScale(axisU, -half), VecScale(axisV, half))),
            VecAdd(collider.pointA, VecAdd(VecScale(axisU, -half), VecScale(axisV, -half))),
            VecAdd(collider.pointA, VecAdd(VecScale(axisU, half), VecScale(axisV, -half)))};
        for (int idx = 0; idx < 4; ++idx) DrawGizmoLine(corner[idx], corner[(idx + 1) % 4], 255, 220, 40);
        DrawGizmoLine(collider.pointA, VecAdd(collider.pointA, VecScale(collider.pointB, 0.2f)), 255, 220, 40);
        return;
    }
    const int red = collider.inside ? 60 : 40;
    const int green = collider.inside ? 140 : 230;
    const int blue = collider.inside ? 255 : 80;
    if (collider.shape == 0) {
        DrawGizmoSphere(collider.pointA, collider.radius, red, green, blue);
        return;
    }
    DrawGizmoSphere(collider.pointA, collider.radius, red, green, blue);
    DrawGizmoSphere(collider.pointB, collider.radius, red, green, blue);
    const Vec3 along = VecSub(collider.pointB, collider.pointA);
    if (VecLen(along) < 1e-5f) return;
    Vec3 axisU{}, axisV{};
    GizmoBasis(VecNorm(along), axisU, axisV);
    const Vec3 spokes[4] = {axisU, axisV, VecScale(axisU, -1.0f), VecScale(axisV, -1.0f)};
    for (const Vec3& spoke : spokes) {
        DrawGizmoLine(VecAdd(collider.pointA, VecScale(spoke, collider.radius)),
                      VecAdd(collider.pointB, VecScale(spoke, collider.radius)), red, green, blue);
    }
}

/** Colliders of the ped and, for every chain that collides, the simulated bones with their collision radius. */
inline void DrawPedGizmos(const TrackedPedSlot& slot) {
    for (const ColliderWorld& collider : slot.debugColliders) DrawGizmoCollider(collider);
    for (const PhysBoneChain& chain : slot.chains) {
        if (chain.collisionRadius <= 0.0f || chain.colliders.empty() || !chain.initialized) continue;
        const int red = chain.collidedLast ? 255 : 240;
        const int green = chain.collidedLast ? 40 : 240;
        const int blue = chain.collidedLast ? 40 : 240;
        const size_t count = chain.worldPos.size();
        for (size_t idx = 0; idx < count; ++idx) {
            // the state of the chain is relative to the origin of the simulation of the ped
            const Vec3 nodeNow = VecAdd(chain.worldPos[idx], slot.simOrigin);
            if (idx + 1 < count) DrawGizmoLine(nodeNow, VecAdd(chain.worldPos[idx + 1], slot.simOrigin), red, green, blue);
            const float along = count > 1u ? static_cast<float>(idx) / static_cast<float>(count - 1u) : 0.0f;
            const float ball = chain.collisionRadius * CollisionRadiusScale(chain.collisionCurve, along);
            DrawGizmoRing(nodeNow, {1.0f, 0.0f, 0.0f}, {0.0f, 1.0f, 0.0f}, ball, 10, red, green, blue);
        }
    }
}

}  // namespace gtav_physbones
