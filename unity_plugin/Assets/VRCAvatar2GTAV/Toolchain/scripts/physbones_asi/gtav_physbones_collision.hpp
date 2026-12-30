#pragma once
/*
 * gtav_physbones_collision.hpp
 * ============================
 * VRCPhysBoneCollider support: world placement of a chain's colliders from the live skeleton, and the push-out that
 * keeps the simulated bones (and the segments between them) out of spheres, capsules and half-space planes, or inside
 * them when the collider is an "inside bounds" one.
 */

#include "gtav_physbones_config.hpp"

#include <cmath>
#include <cstddef>
#include <vector>

namespace gtav_physbones {

inline bool ColliderFinite(Vec3 value) {
    return std::isfinite(value.coord_x) && std::isfinite(value.coord_y) && std::isfinite(value.coord_z);
}

/** `boneWorld` is the skeleton bone the collider hangs from, in the same frame (origin and world axes) as the chain points it will meet. */
inline bool PlaceCollider(const ColliderCfg& cfg, const Mat34V& boneWorld, ColliderWorld& out) {
    if (!std::isfinite(cfg.radius) || !std::isfinite(cfg.height) || cfg.radius < 0.0f || cfg.height < 0.0f) return false;
    if (cfg.shape < 0 || cfg.shape > 2) return false;
    const Vec3 origin = TransformPoint(boneWorld, {0.0f, 0.0f, 0.0f});
    const Vec3 centre = TransformPoint(boneWorld, cfg.pos);
    Vec3 axis = VecNorm(VecSub(TransformPoint(boneWorld, cfg.axis), origin));
    if (!ColliderFinite(centre) || !ColliderFinite(axis)) return false;
    out = ColliderWorld{};
    out.shape = cfg.shape;
    out.radius = cfg.radius;
    out.inside = cfg.inside;
    out.bonesAsSpheres = cfg.bonesAsSpheres;
    if (cfg.shape == 2) {
        out.pointA = centre;
        out.pointB = axis;
    } else if (cfg.shape == 1) {
        // the height covers both caps, the segment is what is left between the two sphere centres
        float half = cfg.height * 0.5f - cfg.radius;
        if (half < 0.0f) half = 0.0f;
        out.pointA = VecAdd(centre, VecScale(axis, half));
        out.pointB = VecSub(centre, VecScale(axis, half));
    } else {
        out.pointA = centre;
        out.pointB = centre;
    }
    return true;
}

inline Vec3 ClosestOnSegment(Vec3 segA, Vec3 segB, Vec3 point) {
    const Vec3 span = VecSub(segB, segA);
    const float lenSq = VecDot(span, span);
    if (lenSq < 1e-12f) return segA;
    float along = VecDot(VecSub(point, segA), span) / lenSq;
    if (along < 0.0f) along = 0.0f;
    if (along > 1.0f) along = 1.0f;
    return VecAdd(segA, VecScale(span, along));
}

/**
 * Where a ball of `ballRadius` at `point` ends up after `collider` pushed it out (or in). `moved` tells whether it
 * touched. `fallback` is the direction used when the ball sits exactly on the collider's axis.
 */
inline Vec3 PushOutOfCollider(const ColliderWorld& collider, Vec3 point, float ballRadius, Vec3 fallback, bool& moved) {
    moved = false;
    if (collider.shape == 2) {
        const float side = VecDot(VecSub(point, collider.pointA), collider.pointB);
        if (!collider.inside) {
            if (side >= ballRadius) return point;
            moved = true;
            return VecAdd(point, VecScale(collider.pointB, ballRadius - side));
        }
        if (side <= -ballRadius) return point;
        moved = true;
        return VecSub(point, VecScale(collider.pointB, side + ballRadius));
    }
    const Vec3 nearest = ClosestOnSegment(collider.pointA, collider.pointB, point);
    Vec3 away = VecSub(point, nearest);
    const float dist = VecLen(away);
    const float wanted = collider.inside ? collider.radius - ballRadius : collider.radius + ballRadius;
    if (collider.inside) {
        if (dist <= wanted) return point;
    } else if (dist >= wanted) {
        return point;
    }
    moved = true;
    away = dist > 1e-6f ? VecScale(away, 1.0f / dist) : VecNorm(fallback);
    return VecAdd(nearest, VecScale(away, wanted > 0.0f ? wanted : 0.0f));
}

/** Multiplier of the PhysBone radius at `along` (0 root .. 1 tip) from the evenly spaced samples. */
inline float CollisionRadiusScale(const std::vector<float>& curve, float along) {
    if (curve.empty()) return 1.0f;
    if (curve.size() == 1u) return curve[0];
    const float clamped = along < 0.0f ? 0.0f : (along > 1.0f ? 1.0f : along);
    const float scaled = clamped * static_cast<float>(curve.size() - 1u);
    size_t low = static_cast<size_t>(scaled);
    if (low + 1u >= curve.size()) low = curve.size() - 2u;
    const float frac = scaled - static_cast<float>(low);
    return curve[low] + (curve[low + 1u] - curve[low]) * frac;
}

/**
 * Pushes the chain nodes (the root stays put) out of every collider. Unless the collider asks for bones as spheres the
 * middle of each segment is tested too, and a push there moves both of its ends. Segment lengths are restored by the caller.
 */
inline bool CollideChain(
    const PhysBoneChain& chain,
    const ColliderWorld* colliders,
    size_t colliderCount,
    Vec3* nodes,
    size_t nodeCount
) {
    if (colliderCount == 0u || chain.collisionRadius <= 0.0f || nodeCount < 2u) return false;
    bool touched = false;
    for (size_t pass = 0; pass < 2u; ++pass) {
        for (size_t slot = 0; slot < colliderCount; ++slot) {
            const ColliderWorld& collider = colliders[slot];
            for (size_t idx = 1; idx < nodeCount; ++idx) {
                const float along = static_cast<float>(idx) / static_cast<float>(nodeCount - 1u);
                const float ball = chain.collisionRadius * CollisionRadiusScale(chain.collisionCurve, along);
                const Vec3 fallback = VecSub(nodes[idx], nodes[idx - 1]);
                bool moved = false;
                nodes[idx] = PushOutOfCollider(collider, nodes[idx], ball, fallback, moved);
                touched = touched || moved;
                if (collider.bonesAsSpheres) continue;
                const Vec3 middle = VecScale(VecAdd(nodes[idx - 1], nodes[idx]), 0.5f);
                const float midAlong = (static_cast<float>(idx) - 0.5f) / static_cast<float>(nodeCount - 1u);
                const float midBall = chain.collisionRadius * CollisionRadiusScale(chain.collisionCurve, midAlong);
                const Vec3 pushed = PushOutOfCollider(collider, middle, midBall, fallback, moved);
                if (!moved) continue;
                touched = true;
                const Vec3 shift = VecSub(pushed, middle);
                nodes[idx] = VecAdd(nodes[idx], shift);
                if (idx > 1u) nodes[idx - 1] = VecAdd(nodes[idx - 1], shift);  // the root of the chain never moves
            }
        }
    }
    return touched;
}

}  // namespace gtav_physbones
