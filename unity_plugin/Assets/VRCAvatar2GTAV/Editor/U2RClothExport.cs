using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    /// <summary>One collision sphere of a Cloth, placed against the humanoid bone it hangs from (world metres).</summary>
    [Serializable]
    internal sealed class U2RClothSphere
    {
        public string anchor = string.Empty;
        public string human_bone = string.Empty;
        public string[] joint_names = new string[0];
        public Vector3[] joint_points = new Vector3[0];
        public Vector3 position;
        public float radius;
    }

    /// <summary>One Unity Cloth component: its particles in the order of `Cloth.coefficients`, placed against the hips.</summary>
    [Serializable]
    internal sealed class U2RClothInfo
    {
        public string path = string.Empty;
        public string mesh = string.Empty;
        public string anchor = string.Empty;
        public string[] joint_names = new string[0];
        public Vector3[] joint_points = new Vector3[0];
        public Vector3[] points = new Vector3[0];
        public Vector3[] normals = new Vector3[0];
        public float[] max_distance = new float[0];       // negative: free
        public float[] sphere_distance = new float[0];    // negative: no back stop
        public int[] triangles = new int[0];
        public U2RClothSphere[] spheres = new U2RClothSphere[0];
        public int[] sphere_pairs = new int[0];           // two sphere indices per capsule; the second is -1 for a ball
        public float stretching_stiffness;
        public float bending_stiffness;
        public float damping;
        public float friction;
        public float world_velocity_scale;
        public float world_acceleration_scale;
        public float solver_frequency;
        public bool use_gravity;
        public bool use_tethers;
        public bool use_virtual_particles;
        public Vector3 external_acceleration;
        public Vector3 random_acceleration;
    }

    /// <summary>Cloth export of the NDMF-processed avatar. Unity keeps one cloth particle per distinct mesh position, in order
    /// of first appearance; the coefficients are listed in that order.</summary>
    internal static class U2RClothExport
    {
        private const float Unlimited = 1e30f;

        /// <summary>True when the avatar has an enabled Cloth, so it needs the bake even without an animator export.</summary>
        public static bool HasCloth(GameObject avatar)
        {
            if (avatar == null) return false;
            foreach (Cloth cloth in avatar.GetComponentsInChildren<Cloth>(true))
            {
                if (cloth != null && cloth.enabled) return true;
            }
            return false;
        }

        public static U2RClothInfo[] Collect(GameObject clone)
        {
            var rows = new List<U2RClothInfo>();
            try
            {
                Animator animator = clone.GetComponent<Animator>();
                Transform hips = animator != null && animator.isHuman ? animator.GetBoneTransform(HumanBodyBones.Hips) : null;
                if (hips == null) return rows.ToArray();
                var humanBones = new Dictionary<Transform, HumanBodyBones>();
                for (int bone = 0; bone < (int)HumanBodyBones.LastBone; bone++)
                {
                    Transform found = animator.GetBoneTransform((HumanBodyBones)bone);
                    if (found != null) humanBones[found] = (HumanBodyBones)bone;
                }
                foreach (Cloth cloth in clone.GetComponentsInChildren<Cloth>(true))
                {
                    if (cloth == null || !cloth.enabled) continue;
                    U2RClothInfo info = Describe(cloth, clone.transform, hips, humanBones);
                    if (info != null) rows.Add(info);
                }
                if (rows.Count > 0) Debug.Log("[Vrc2Gtav] Cloth components exported: " + rows.Count);
            }
            catch (Exception clothEx)
            {
                Debug.LogWarning("[Vrc2Gtav] Cloth export skipped: " + clothEx.Message);
            }
            return rows.ToArray();
        }

        private static U2RClothInfo Describe(Cloth cloth, Transform root, Transform hips, Dictionary<Transform, HumanBodyBones> humanBones)
        {
            var renderer = cloth.GetComponent<SkinnedMeshRenderer>();
            if (renderer == null || renderer.sharedMesh == null) return null;
            Mesh shared = renderer.sharedMesh;
            ClothSkinningCoefficient[] coefficients = cloth.coefficients;
            Vector3[] local = shared.vertices;
            var particleOf = new int[local.Length];
            var firstVertex = new List<int>();
            var welded = new Dictionary<Vector3, int>(new ExactPosition());
            for (int vertex = 0; vertex < local.Length; vertex++)
            {
                if (!welded.TryGetValue(local[vertex], out int particle))
                {
                    particle = firstVertex.Count;
                    welded.Add(local[vertex], particle);
                    firstVertex.Add(vertex);
                }
                particleOf[vertex] = particle;
            }
            if (coefficients.Length != firstVertex.Count)
            {
                Debug.LogWarning("[Vrc2Gtav] Cloth '" + cloth.name + "' has " + coefficients.Length + " coefficients for "
                    + firstVertex.Count + " mesh positions; it was not exported.");
                return null;
            }

            var baked = new Mesh();
            renderer.BakeMesh(baked, true);
            Vector3[] posed = baked.vertices;
            Vector3[] posedNormals = baked.normals;
            Matrix4x4 toWorld = Matrix4x4.TRS(renderer.transform.position, renderer.transform.rotation, Vector3.one);
            Quaternion toHips = Quaternion.Inverse(hips.rotation);

            var info = new U2RClothInfo
            {
                path = PathOf(cloth.transform, root),
                mesh = shared.name,
                anchor = hips.name,
                points = new Vector3[firstVertex.Count],
                normals = new Vector3[firstVertex.Count],
                max_distance = new float[firstVertex.Count],
                sphere_distance = new float[firstVertex.Count],
                stretching_stiffness = cloth.stretchingStiffness,
                bending_stiffness = cloth.bendingStiffness,
                damping = cloth.damping,
                friction = cloth.friction,
                world_velocity_scale = cloth.worldVelocityScale,
                world_acceleration_scale = cloth.worldAccelerationScale,
                solver_frequency = cloth.clothSolverFrequency,
                use_gravity = cloth.useGravity,
                use_tethers = cloth.useTethers,
                use_virtual_particles = cloth.useVirtualParticles > 0f,
                external_acceleration = cloth.externalAcceleration,
                random_acceleration = cloth.randomAcceleration,
            };
            DescribeFrame(hips, humanBones, out info.joint_names, out info.joint_points);
            for (int particle = 0; particle < firstVertex.Count; particle++)
            {
                int vertex = firstVertex[particle];
                info.points[particle] = toHips * (toWorld.MultiplyPoint3x4(posed[vertex]) - hips.position);
                Vector3 normal = vertex < posedNormals.Length ? posedNormals[vertex] : Vector3.up;
                info.normals[particle] = toHips * (renderer.transform.rotation * normal);
                ClothSkinningCoefficient limit = coefficients[particle];
                info.max_distance[particle] = limit.maxDistance < Unlimited ? limit.maxDistance : -1f;
                info.sphere_distance[particle] = limit.collisionSphereDistance < Unlimited ? limit.collisionSphereDistance : -1f;
            }
            UnityEngine.Object.DestroyImmediate(baked);

            var triangles = new List<int>();
            for (int submesh = 0; submesh < shared.subMeshCount; submesh++)
            {
                if (shared.GetTopology(submesh) != MeshTopology.Triangles) continue;
                int[] indices = shared.GetTriangles(submesh);
                for (int corner = 0; corner + 2 < indices.Length; corner += 3)
                {
                    int first = particleOf[indices[corner]], second = particleOf[indices[corner + 1]], third = particleOf[indices[corner + 2]];
                    if (first == second || second == third || first == third) continue;
                    triangles.Add(first);
                    triangles.Add(second);
                    triangles.Add(third);
                }
            }
            info.triangles = triangles.ToArray();
            CollectColliders(cloth, hips, humanBones, info);
            return info;
        }

        private static void CollectColliders(Cloth cloth, Transform hips, Dictionary<Transform, HumanBodyBones> humanBones, U2RClothInfo info)
        {
            var spheres = new List<U2RClothSphere>();
            var pairs = new List<int>();
            var indexOf = new Dictionary<SphereCollider, int>();
            int Add(SphereCollider collider)
            {
                if (collider == null) return -1;
                if (indexOf.TryGetValue(collider, out int found)) return found;
                found = spheres.Count;
                indexOf.Add(collider, found);
                spheres.Add(Sphere(collider.transform, collider.transform.TransformPoint(collider.center),
                    collider.radius * Largest(collider.transform.lossyScale), hips, humanBones));
                return found;
            }
            foreach (ClothSphereColliderPair pair in cloth.sphereColliders ?? new ClothSphereColliderPair[0])
            {
                int first = Add(pair.first), second = Add(pair.second);
                if (first < 0) { first = second; second = -1; }
                if (first < 0) continue;
                pairs.Add(first);
                pairs.Add(second);
            }
            foreach (CapsuleCollider capsule in cloth.capsuleColliders ?? new CapsuleCollider[0])
            {
                if (capsule == null) continue;
                Transform node = capsule.transform;
                Vector3 axis = capsule.direction == 0 ? Vector3.right : capsule.direction == 1 ? Vector3.up : Vector3.forward;
                Vector3 lossy = node.lossyScale;
                float along = Mathf.Abs(Vector3.Dot(lossy, axis));
                float across = Largest(Vector3.Scale(lossy, Vector3.one - axis));
                float radius = capsule.radius * across;
                float half = Mathf.Max(0f, capsule.height * along * 0.5f - radius);
                Vector3 centre = node.TransformPoint(capsule.center);
                Vector3 offset = node.rotation * axis * half;
                pairs.Add(spheres.Count);
                pairs.Add(spheres.Count + 1);
                spheres.Add(Sphere(node, centre + offset, radius, hips, humanBones));
                spheres.Add(Sphere(node, centre - offset, radius, hips, humanBones));
            }
            info.spheres = spheres.ToArray();
            info.sphere_pairs = pairs.ToArray();
        }

        private static U2RClothSphere Sphere(Transform node, Vector3 centre, float radius, Transform hips,
            Dictionary<Transform, HumanBodyBones> humanBones)
        {
            Transform anchor = node;
            while (anchor != null && !humanBones.ContainsKey(anchor)) anchor = anchor.parent;
            if (anchor == null) anchor = hips;
            var sphere = new U2RClothSphere
            {
                anchor = anchor.name,
                human_bone = humanBones[anchor].ToString(),
                position = Quaternion.Inverse(anchor.rotation) * (centre - anchor.position),
                radius = radius,
            };
            DescribeFrame(anchor, humanBones, out sphere.joint_names, out sphere.joint_points);
            return sphere;
        }

        /// <summary>Humanoid joints that keep their place in the anchor's frame; the builder finds the same joints in Blender.</summary>
        private static void DescribeFrame(Transform anchor, Dictionary<Transform, HumanBodyBones> humanBones,
            out string[] names, out Vector3[] points)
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
            names = new string[joints.Count];
            points = new Vector3[joints.Count];
            for (int index = 0; index < joints.Count; index++)
            {
                names[index] = joints[index].name;
                points[index] = toAnchor * (joints[index].position - anchor.position);
            }
        }

        private static float Largest(Vector3 scale)
        {
            return Mathf.Max(Mathf.Abs(scale.x), Mathf.Max(Mathf.Abs(scale.y), Mathf.Abs(scale.z)));
        }

        private static string PathOf(Transform node, Transform root)
        {
            string path = node.name;
            for (Transform parent = node.parent; parent != null && parent != root; parent = parent.parent) path = parent.name + "/" + path;
            return path;
        }

        private sealed class ExactPosition : IEqualityComparer<Vector3>
        {
            public bool Equals(Vector3 left, Vector3 right) => left.x == right.x && left.y == right.y && left.z == right.z;
            public int GetHashCode(Vector3 value) => value.x.GetHashCode() ^ (value.y.GetHashCode() * 397) ^ (value.z.GetHashCode() * 7919);
        }
    }

    // Meshes the FX layer deforms with bones that are not the body's: a fan opened and closed by turning its ribs.
    // The game has no such bones, so Unity bakes the vertices themselves: how the starting state differs from the
    // model, and one blendshape per other pose, which the exported copies of the clips then drive.
    internal static class U2RPoseShapeExport
    {
        private const string Prefix = "u2r_pose_";

        private sealed class Piece
        {
            public SkinnedMeshRenderer skin;
            public string path;
            public Vector3[] rest, start;
            public readonly List<Vector3[]> poses = new List<Vector3[]>();
        }

        // original clip -> the blendshape values its saved copy gets (renderer path, shape, weight)
        private static readonly Dictionary<AnimationClip, List<(string, string, float)>> curves =
            new Dictionary<AnimationClip, List<(string, string, float)>>();

        // Works on a throwaway copy: running the Animator changes shapes and switches that the rest of the export reads
        public static string Capture(GameObject avatar, string outFile)
        {
            curves.Clear();
            var copy = UnityEngine.Object.Instantiate(avatar);
            copy.name = avatar.name;
            try { return CaptureFrom(copy, outFile); }
            catch (Exception err)
            {
                curves.Clear();
                Debug.LogWarning("[VRCAvatar2GTAV] pose shapes skipped: " + err.Message);
                return string.Empty;
            }
            finally { UnityEngine.Object.DestroyImmediate(copy); }
        }

        private static string CaptureFrom(GameObject clone, string outFile)
        {
            var animator = clone.GetComponent<Animator>();
            var controller = FxController(clone);
            if (animator == null || controller == null) return string.Empty;
            var body = new HashSet<Transform>();
            if (animator.isHuman)
                for (int bone = 0; bone < (int)HumanBodyBones.LastBone; bone++)
                    if (animator.GetBoneTransform((HumanBodyBones)bone) != null) body.Add(animator.GetBoneTransform((HumanBodyBones)bone));
            var clips = new Dictionary<AnimationClip, HashSet<Transform>>();
            foreach (var clip in controller.animationClips.Distinct())
            {
                var moved = new HashSet<Transform>();
                foreach (var binding in AnimationUtility.GetCurveBindings(clip))
                {
                    if (binding.type != typeof(Transform)) continue;
                    var target = clone.transform.Find(binding.path);
                    if (target != null && target != clone.transform && !body.Contains(target)) moved.Add(target);
                }
                if (moved.Count > 0) clips[clip] = moved;
            }
            if (clips.Count == 0) return string.Empty;
            var all = new HashSet<Transform>(clips.Values.SelectMany(set => set));
            var pieces = clone.GetComponentsInChildren<SkinnedMeshRenderer>(true)
                .Where(skin => skin.sharedMesh != null && skin.bones.Any(bone => bone != null && all.Contains(bone)))
                .Select(skin => new Piece { skin = skin, path = AnimationUtility.CalculateTransformPath(skin.transform, clone.transform) })
                .ToList();
            if (pieces.Count == 0) return string.Empty;

            var model = Locals(clone.GetComponentsInChildren<Transform>(true));
            foreach (var piece in pieces) piece.rest = Bake(clone, piece.skin);
            var restPlaces = all.SelectMany(node => node.GetComponentsInChildren<Transform>(true)).Distinct()
                .ToDictionary(node => node, node => clone.transform.worldToLocalMatrix * node.localToWorldMatrix);
            // the starting state, as the Animator itself leaves the moved bones; only those are kept, the body stays
            var previous = animator.runtimeAnimatorController;
            animator.runtimeAnimatorController = controller;
            animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;   // no camera in batch mode
            animator.enabled = true;
            animator.Rebind();
            ApplyDefaults(animator, clone);
            for (int step = 0; step < 3; step++) animator.Update(1f);
            var startLocals = Locals(all);
            animator.runtimeAnimatorController = previous;
            Restore(model);
            Restore(startLocals);
            Hang(clone, pieces);
            foreach (var piece in pieces) piece.start = Bake(clone, piece.skin);
            var bones = Moved(clone, restPlaces);

            foreach (var entry in clips)
            {
                entry.Key.SampleAnimation(clone, entry.Key.length);
                var posed = Locals(entry.Value);
                Restore(model);
                Restore(startLocals);
                Restore(posed);
                Hang(clone, pieces);
                var values = new List<(string, string, float)>();
                foreach (var piece in pieces)
                {
                    if (!piece.skin.bones.Any(bone => bone != null && entry.Value.Contains(bone))) continue;
                    var shape = Bake(clone, piece.skin);
                    int found = -1;
                    if (Differs(shape, piece.start))
                    {
                        found = piece.poses.FindIndex(known => !Differs(known, shape));
                        if (found < 0) { found = piece.poses.Count; piece.poses.Add(shape); }
                    }
                    for (int pose = 0; pose <= found; pose++) values.Add((piece.path, Prefix + pose, pose == found ? 100f : 0f));
                }
                curves[entry.Key] = values;
                Restore(model);
            }
            // every clip of a piece sets all its poses, so that leaving one returns the mesh to the next one's shape
            foreach (var entry in clips)
                foreach (var piece in pieces.Where(item => Moves(item, entry.Value)))
                    for (int pose = 0; pose < piece.poses.Count; pose++)
                        if (!curves[entry.Key].Any(value => value.Item1 == piece.path && value.Item2 == Prefix + pose))
                            curves[entry.Key].Add((piece.path, Prefix + pose, 0f));
            Restore(model);

            using (var writer = new BinaryWriter(File.Create(outFile)))
            {
                writer.Write(Encoding.ASCII.GetBytes("U2PS"));
                writer.Write(pieces.Count);
                foreach (var piece in pieces)
                {
                    Text(writer, piece.skin.name);
                    writer.Write(piece.rest.Length);
                    Points(writer, piece.rest, null);
                    Points(writer, piece.start, piece.rest);
                    writer.Write(piece.poses.Count);
                    for (int pose = 0; pose < piece.poses.Count; pose++)
                    {
                        Text(writer, Prefix + pose);
                        Points(writer, piece.poses[pose], piece.start);
                    }
                }
                writer.Write(bones.Count);
                foreach (var (bone, at, delta) in bones)
                {
                    Text(writer, bone);
                    Points(writer, new[] { at }, null);
                    for (int cell = 0; cell < 12; cell++) writer.Write(delta[cell / 4, cell % 4]);   // 3x4, row major
                }
            }
            return outFile;

            bool Moves(Piece item, HashSet<Transform> moved) => item.skin.bones.Any(bone => bone != null && moved.Contains(bone));
        }

        // Where the starting state leaves every transform that moved: the ped's bones go there too, or the physics
        // would swing a folded fan's cords about the places they had when it was open
        private static List<(string, Vector3, Matrix4x4)> Moved(GameObject clone, Dictionary<Transform, Matrix4x4> rest)
        {
            var found = new List<(string, Vector3, Matrix4x4)>();
            foreach (var pair in rest)
            {
                var now = clone.transform.worldToLocalMatrix * pair.Key.localToWorldMatrix;
                var delta = now * pair.Value.inverse;
                if ((now.GetColumn(3) - pair.Value.GetColumn(3)).sqrMagnitude > 1e-6f ||
                    Quaternion.Angle(now.rotation, pair.Value.rotation) > 0.5f)
                    found.Add((pair.Key.name, pair.Value.GetColumn(3), delta));
            }
            return found;
        }

        // The rest pose PhysBone gravity gives: each bone of a chain turns towards the ground by `gravity` of the way,
        // less `gravityFalloff`, which removes it at the authored pose. The cords of a folding fan hang this way.
        private static void Hang(GameObject clone, List<Piece> pieces)
        {
            foreach (var comp in clone.GetComponentsInChildren<Component>(false))
            {
                if (comp == null || comp.GetType().Name != "VRCPhysBone" || (comp is Behaviour behaviour && !behaviour.enabled)) continue;
                float gravity = Value(comp, "gravity", 0f) * (1f - Value(comp, "gravityFalloff", 0f));
                var root = Value<Transform>(comp, "rootTransform", null);
                if (root == null) root = comp.transform;
                if (Mathf.Abs(gravity) < 0.001f || !pieces.Any(piece => piece.skin.bones.Any(bone => bone != null && bone.IsChildOf(root)))) continue;
                var ignored = Value<List<Transform>>(comp, "ignoreTransforms", null);
                var curve = Value<AnimationCurve>(comp, "gravityCurve", null);
                var end = Value(comp, "endpointPosition", Vector3.zero);
                float levels = Mathf.Max(1, Levels(root, ignored) - 1);
                Turn(root, 0);

                void Turn(Transform bone, int level)
                {
                    var children = Children(bone, ignored);
                    var toward = children.Count > 0
                        ? children.Aggregate(Vector3.zero, (sum, child) => sum + child.position) / children.Count - bone.position
                        : bone.TransformVector(end);
                    float share = gravity * (curve != null && curve.length > 0 ? curve.Evaluate(level / levels) : 1f);
                    if (toward.sqrMagnitude > 1e-10f)
                    {
                        var down = share > 0f ? Vector3.down : Vector3.up;
                        var hung = Vector3.Slerp(toward.normalized, down, Mathf.Clamp01(Mathf.Abs(share)));
                        bone.rotation = Quaternion.FromToRotation(toward, hung) * bone.rotation;
                    }
                    foreach (var child in children) Turn(child, level + 1);
                }
            }
        }

        private static List<Transform> Children(Transform bone, List<Transform> ignored) =>
            bone.Cast<Transform>().Where(child => ignored == null || !ignored.Contains(child)).ToList();

        private static int Levels(Transform bone, List<Transform> ignored) =>
            1 + Children(bone, ignored).Select(child => Levels(child, ignored)).DefaultIfEmpty(0).Max();

        private static T Value<T>(object source, string field, T fallback)
        {
            var found = source.GetType().GetField(field);
            return found != null && found.GetValue(source) is T value ? value : fallback;
        }

        // Adds the blendshape curves to the in-memory copy of a clip that is about to be saved (never to the asset)
        public static void Decorate(Dictionary<UnityEngine.Object, UnityEngine.Object> copies)
        {
            foreach (var pair in copies)
            {
                if (!(pair.Key is AnimationClip original) || !curves.TryGetValue(original, out var values)) continue;
                var copy = (AnimationClip)pair.Value;
                foreach (var (path, shape, weight) in values)
                    AnimationUtility.SetEditorCurve(copy, EditorCurveBinding.FloatCurve(path, typeof(SkinnedMeshRenderer), "blendShape." + shape),
                        AnimationCurve.Constant(0f, Mathf.Max(copy.length, 1f / 60f), weight));
            }
        }

        private static AnimatorController FxController(GameObject clone)
        {
            var descriptor = Descriptor(clone);
            if (descriptor == null) return null;
            using (var data = new SerializedObject(descriptor))
            {
                var layers = data.FindProperty("baseAnimationLayers");
                for (int i = 0; layers != null && i < layers.arraySize; i++)
                {
                    var entry = layers.GetArrayElementAtIndex(i);
                    var kind = entry.FindPropertyRelative("type");
                    if (kind != null && kind.intValue == 5)   // VRCAvatarDescriptor.AnimLayerType.FX
                        return entry.FindPropertyRelative("animatorController")?.objectReferenceValue as AnimatorController;
                }
            }
            return null;
        }

        private static Component Descriptor(GameObject clone) =>
            clone.GetComponents<Component>().FirstOrDefault(comp => comp != null && comp.GetType().Name == "VRCAvatarDescriptor");

        // VRChat starts every parameter at the avatar's expression parameter value, not at the controller's
        private static void ApplyDefaults(Animator animator, GameObject clone)
        {
            var values = new Dictionary<string, float> { { "Upright", 1f }, { "TrackingType", 3f }, { "Grounded", 1f }, { "IsLocal", 1f } };
            using (var data = new SerializedObject(Descriptor(clone)))
            {
                var asset = data.FindProperty("expressionParameters")?.objectReferenceValue;
                if (asset != null)
                    using (var parameters = new SerializedObject(asset))
                    {
                        var list = parameters.FindProperty("parameters");
                        for (int i = 0; list != null && i < list.arraySize; i++)
                        {
                            var entry = list.GetArrayElementAtIndex(i);
                            values[entry.FindPropertyRelative("name").stringValue] = entry.FindPropertyRelative("defaultValue").floatValue;
                        }
                    }
            }
            foreach (var parameter in animator.parameters)
            {
                if (!values.TryGetValue(parameter.name, out float value)) continue;
                if (parameter.type == AnimatorControllerParameterType.Float) animator.SetFloat(parameter.nameHash, value);
                else if (parameter.type == AnimatorControllerParameterType.Int) animator.SetInteger(parameter.nameHash, Mathf.RoundToInt(value));
                else animator.SetBool(parameter.nameHash, value > 0.5f);
            }
        }

        private static List<(Transform, Vector3, Quaternion, Vector3)> Locals(IEnumerable<Transform> nodes) =>
            nodes.Select(node => (node, node.localPosition, node.localRotation, node.localScale)).ToList();

        private static void Restore(List<(Transform, Vector3, Quaternion, Vector3)> saved)
        {
            foreach (var (node, position, rotation, scale) in saved)
            {
                node.localPosition = position;
                node.localRotation = rotation;
                node.localScale = scale;
            }
        }

        private static Vector3[] Bake(GameObject clone, SkinnedMeshRenderer skin)
        {
            var mesh = new Mesh();
            skin.BakeMesh(mesh, true);
            var place = skin.transform.localToWorldMatrix;   // what BakeMesh(useScale) is relative to
            var points = mesh.vertices;
            for (int i = 0; i < points.Length; i++) points[i] = clone.transform.InverseTransformPoint(place.MultiplyPoint3x4(points[i]));
            UnityEngine.Object.DestroyImmediate(mesh);
            return points;
        }

        private static bool Differs(Vector3[] one, Vector3[] other)
        {
            for (int i = 0; i < one.Length; i++)
                if ((one[i] - other[i]).sqrMagnitude > 4e-6f) return true;   // 2 mm
            return false;
        }

        private static void Text(BinaryWriter writer, string value)
        {
            var bytes = Encoding.UTF8.GetBytes(value);
            writer.Write(bytes.Length);
            writer.Write(bytes);
        }

        private static void Points(BinaryWriter writer, Vector3[] points, Vector3[] from)
        {
            for (int i = 0; i < points.Length; i++)
            {
                var point = from == null ? points[i] : points[i] - from[i];
                writer.Write(point.x);
                writer.Write(point.y);
                writer.Write(point.z);
            }
        }
    }
}
