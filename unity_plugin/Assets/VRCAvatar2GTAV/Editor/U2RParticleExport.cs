using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    /// <summary>One ParticleSystem of the (NDMF-processed) avatar, placed against the humanoid bone it hangs from.
    /// Lengths are world metres of the Unity scene; vectors are in that bone's orientation.</summary>
    [Serializable]
    internal sealed class U2RParticleInfo
    {
        public string path = string.Empty;
        public string[] chain_paths = new string[0];
        public bool[] chain_active = new bool[0];
        public string anchor = string.Empty;
        public string human_bone = string.Empty;
        public string[] joint_names = new string[0];
        public Vector3[] joint_points = new Vector3[0];
        public Vector3 position;
        public Vector3 forward;
        public Vector3 upward;
        public float duration;
        public bool looping;
        public bool play_on_awake;
        public float start_delay;
        public Vector2 lifetime;
        public Vector2 speed;
        public Vector2 size;
        public Vector2 rotation;
        public Vector2 gravity;
        public Color color_low;
        public Color color_high;
        public bool world_space;
        public int max_particles;
        public float rate;
        public float[] burst_times = new float[0];
        public float[] burst_counts = new float[0];
        public int shape = -1;
        public float shape_radius;
        public float shape_angle;
        public Vector3[] velocity = new Vector3[0];
        public float speed_limit = -1f;
        public float dampen;
        public float[] size_curve = new float[0];
        public Color[] color_curve = new Color[0];
        public Vector2 spin;
        public int render_mode;
        public float length_scale;
        public float speed_scale;
        public float mesh_extent = 1f;                // largest side of the particle mesh, which the size multiplies
        public string texture = string.Empty;
        public Color tint = Color.white;
        public bool additive;
        public bool add_color;                        // particle color added to the texture, not multiplied
        public float cutoff = -1f;                    // alpha test threshold of a cutout material
        public bool alpha_from_gray;                  // the texture importer makes the alpha from the color
        public int tiles_x = 1;
        public int tiles_y = 1;
        public string parent_system = string.Empty;   // set for sub-emitters: they fire from the particles of that system
        public int parent_trigger;                    // 0 birth, 1 collision, 2 death
    }

    /// <summary>Generic particle export of the NDMF-processed avatar. Only effects the avatar has to switch on are ported:
    /// emitters running from the start (and everything fired by them) stay out of the game.</summary>
    internal static class U2RParticleExport
    {
        private const int CurveSamples = 8;

        public static U2RParticleInfo[] Collect(GameObject clone)
        {
            var rows = new List<U2RParticleInfo>();
            Animator animator = clone.GetComponent<Animator>();
            if (animator == null || !animator.isHuman) return rows.ToArray();
            var humanBones = new Dictionary<Transform, HumanBodyBones>();
            for (int bone = 0; bone < (int)HumanBodyBones.LastBone; bone++)
            {
                Transform found = animator.GetBoneTransform((HumanBodyBones)bone);
                if (found != null) humanBones[found] = (HumanBodyBones)bone;
            }
            Transform hips = animator.GetBoneTransform(HumanBodyBones.Hips);
            if (hips == null) return rows.ToArray();
            var bySystem = new Dictionary<ParticleSystem, U2RParticleInfo>();
            ParticleSystem[] systems = clone.GetComponentsInChildren<ParticleSystem>(true);
            foreach (ParticleSystem system in systems)
            {
                var renderer = system.GetComponent<ParticleSystemRenderer>();
                if (renderer == null || !StartsSwitchedOff(system.transform, clone.transform)) continue;
                Transform anchor = system.transform;
                while (anchor != null && !humanBones.ContainsKey(anchor)) anchor = anchor.parent;
                if (anchor == null) anchor = hips;
                U2RParticleInfo info = Describe(system, renderer, anchor, clone.transform);
                info.human_bone = humanBones[anchor].ToString();
                DescribeAnchorFrame(anchor, humanBones, info);
                bySystem[system] = info;
                rows.Add(info);
            }
            foreach (ParticleSystem system in systems)
            {
                ParticleSystem.SubEmittersModule subs = system.subEmitters;
                if (!subs.enabled || !bySystem.TryGetValue(system, out U2RParticleInfo parent)) continue;
                for (int index = 0; index < subs.subEmittersCount; index++)
                {
                    ParticleSystem child = subs.GetSubEmitterSystem(index);
                    if (child == null || !bySystem.TryGetValue(child, out U2RParticleInfo info)) continue;
                    ParticleSystemSubEmitterType kind = subs.GetSubEmitterType(index);
                    info.parent_system = parent.path;
                    info.parent_trigger = kind == ParticleSystemSubEmitterType.Birth ? 0 : kind == ParticleSystemSubEmitterType.Collision ? 1 : 2;
                }
            }
            return rows.ToArray();
        }

        /// <summary>Joints that keep their place in the anchor's frame whatever the pose (its humanoid children); the builder
        /// finds the same joints in Blender and gets the anchor's orientation there without assuming an axis convention.</summary>
        private static void DescribeAnchorFrame(Transform anchor, Dictionary<Transform, HumanBodyBones> humanBones, U2RParticleInfo info)
        {
            var joints = new List<Transform>();
            foreach (Transform bone in humanBones.Keys)
            {
                Transform parent = bone.parent;
                while (parent != null && !humanBones.ContainsKey(parent)) parent = parent.parent;
                if (parent == anchor) joints.Add(bone);
            }
            for (Transform parent = anchor.parent; parent != null && joints.Count < 2; parent = parent.parent)
            {
                if (humanBones.ContainsKey(parent)) joints.Add(parent);
            }
            Quaternion toAnchor = Quaternion.Inverse(anchor.rotation);
            info.joint_names = new string[joints.Count];
            info.joint_points = new Vector3[joints.Count];
            for (int index = 0; index < joints.Count; index++)
            {
                info.joint_names[index] = joints[index].name;
                info.joint_points[index] = toAnchor * (joints[index].position - anchor.position);
            }
        }

        private static bool StartsSwitchedOff(Transform node, Transform root)
        {
            for (Transform walk = node; walk != null && walk != root; walk = walk.parent)
            {
                if (!walk.gameObject.activeSelf) return true;
            }
            return false;
        }

        private static string PathOf(Transform node, Transform root)
        {
            string path = node.name;
            for (Transform parent = node.parent; parent != null && parent != root; parent = parent.parent) path = parent.name + "/" + path;
            return path;
        }

        private static Vector2 Range(ParticleSystem.MinMaxCurve curve, float scale)
        {
            return new Vector2(curve.Evaluate(0f, 0f), curve.Evaluate(0f, 1f)) * scale;
        }

        private static U2RParticleInfo Describe(ParticleSystem system, ParticleSystemRenderer renderer, Transform anchor, Transform root)
        {
            ParticleSystem.MainModule main = system.main;
            Transform node = system.transform;
            float scale = main.scalingMode == ParticleSystemScalingMode.Hierarchy ? Mathf.Abs(node.lossyScale.x)
                : main.scalingMode == ParticleSystemScalingMode.Local ? Mathf.Abs(node.localScale.x) : 1f;
            var paths = new List<string>();
            var actives = new List<bool>();
            for (Transform walk = node; walk != null && walk != root; walk = walk.parent)
            {
                paths.Add(PathOf(walk, root));
                actives.Add(walk.gameObject.activeSelf);
            }
            ParticleSystem.ShapeModule shape = system.shape;
            Quaternion aim = shape.enabled ? node.rotation * Quaternion.Euler(shape.rotation) : node.rotation;
            Vector3 origin = shape.enabled ? node.position + node.rotation * (shape.position * scale) : node.position;
            Quaternion toAnchor = Quaternion.Inverse(anchor.rotation);
            var info = new U2RParticleInfo
            {
                path = PathOf(node, root),
                chain_paths = paths.ToArray(),
                chain_active = actives.ToArray(),
                anchor = anchor.name,
                position = toAnchor * (origin - anchor.position),
                forward = toAnchor * (aim * Vector3.forward),
                upward = toAnchor * (aim * Vector3.up),
                duration = main.duration,
                looping = main.loop,
                play_on_awake = main.playOnAwake,
                start_delay = main.startDelay.Evaluate(0f, 0.5f),
                lifetime = Range(main.startLifetime, 1f),
                speed = Range(main.startSpeed, scale),
                size = Range(main.startSize, scale),
                rotation = Range(main.startRotation, 1f),
                gravity = Range(main.gravityModifier, 1f),
                color_low = main.startColor.Evaluate(0f, 0f),
                color_high = main.startColor.Evaluate(0f, 1f),
                world_space = main.simulationSpace == ParticleSystemSimulationSpace.World,
                max_particles = main.maxParticles,
                render_mode = renderer.enabled ? (int)renderer.renderMode : (int)ParticleSystemRenderMode.None,
                length_scale = renderer.lengthScale,
                speed_scale = renderer.velocityScale,
            };
            if (renderer.renderMode == ParticleSystemRenderMode.Mesh && renderer.mesh != null)
            {
                Vector3 box = renderer.mesh.bounds.size;
                info.mesh_extent = Mathf.Max(box.x, Mathf.Max(box.y, box.z));
            }
            ParticleSystem.EmissionModule emission = system.emission;
            if (emission.enabled)
            {
                info.rate = emission.rateOverTime.Evaluate(0f, 0.5f);
                var times = new List<float>();
                var counts = new List<float>();
                var bursts = new ParticleSystem.Burst[emission.burstCount];
                emission.GetBursts(bursts);
                foreach (ParticleSystem.Burst burst in bursts)
                {
                    times.Add(burst.time);
                    counts.Add(burst.count.Evaluate(0f, 0.5f));
                }
                info.burst_times = times.ToArray();
                info.burst_counts = counts.ToArray();
            }
            if (shape.enabled)
            {
                info.shape = (int)shape.shapeType;
                info.shape_radius = shape.radius * scale;
                info.shape_angle = shape.angle;
            }
            ParticleSystem.VelocityOverLifetimeModule drift = system.velocityOverLifetime;
            ParticleSystem.SizeOverLifetimeModule grow = system.sizeOverLifetime;
            ParticleSystem.ColorOverLifetimeModule fade = system.colorOverLifetime;
            info.velocity = new Vector3[CurveSamples];
            info.size_curve = new float[CurveSamples];
            info.color_curve = new Color[CurveSamples];
            Quaternion driftTurn = toAnchor * (drift.enabled && drift.space == ParticleSystemSimulationSpace.World ? Quaternion.identity : node.rotation);
            for (int index = 0; index < CurveSamples; index++)
            {
                float time = index / (CurveSamples - 1f);
                info.velocity[index] = drift.enabled
                    ? driftTurn * (new Vector3(drift.x.Evaluate(time, 0.5f), drift.y.Evaluate(time, 0.5f), drift.z.Evaluate(time, 0.5f)) * scale)
                    : Vector3.zero;
                info.size_curve[index] = grow.enabled ? grow.size.Evaluate(time, 0.5f) : 1f;
                info.color_curve[index] = fade.enabled ? fade.color.Evaluate(time, 0.5f) : Color.white;
            }
            ParticleSystem.LimitVelocityOverLifetimeModule limit = system.limitVelocityOverLifetime;
            if (limit.enabled)
            {
                info.speed_limit = limit.limit.Evaluate(0f, 0.5f) * scale;
                info.dampen = limit.dampen;
            }
            ParticleSystem.RotationOverLifetimeModule turn = system.rotationOverLifetime;
            info.spin = turn.enabled ? Range(turn.z, 1f) : Vector2.zero;
            ParticleSystem.TextureSheetAnimationModule sheet = system.textureSheetAnimation;
            if (sheet.enabled)
            {
                info.tiles_x = Mathf.Max(1, sheet.numTilesX);
                info.tiles_y = Mathf.Max(1, sheet.numTilesY);
            }
            DescribeMaterial(renderer.sharedMaterial != null ? renderer.sharedMaterial : renderer.trailMaterial, info);
            return info;
        }

        private static void DescribeMaterial(Material material, U2RParticleInfo info)
        {
            if (material == null) return;
            Texture texture = material.mainTexture;
            string asset = texture != null ? AssetDatabase.GetAssetPath(texture) : string.Empty;
            if (!string.IsNullOrEmpty(asset) && File.Exists(asset)) info.texture = Path.GetFullPath(asset);
            var importer = string.IsNullOrEmpty(asset) ? null : AssetImporter.GetAtPath(asset) as TextureImporter;
            info.alpha_from_gray = importer != null && importer.alphaSource == TextureImporterAlphaSource.FromGrayScale;
            if (material.IsKeywordEnabled("_ALPHATEST_ON") && material.HasProperty("_Cutoff")) info.cutoff = material.GetFloat("_Cutoff");
            info.add_color = material.HasProperty("_ColorMode") && Mathf.RoundToInt(material.GetFloat("_ColorMode")) == 1;
            if (material.HasProperty("_TintColor")) info.tint = material.GetColor("_TintColor") * 2f;   // legacy particle shaders double it
            else if (material.HasProperty("_Color")) info.tint = material.GetColor("_Color");
            string shaderName = material.shader != null ? material.shader.name : string.Empty;
            info.additive = shaderName.IndexOf("Add", StringComparison.OrdinalIgnoreCase) >= 0
                || (material.HasProperty("_DstBlend") && Mathf.RoundToInt(material.GetFloat("_DstBlend")) == 1);
        }
    }
}
