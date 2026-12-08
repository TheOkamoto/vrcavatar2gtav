using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    [Serializable]
    internal sealed class Vrc2GtavLoopMotionInfo
    {
        public string[] bones = new string[0];   // bones of a skinned mesh that follow; none: the whole mesh does
        public float period;                      // seconds of one loop
        public float[] samples = new float[0];   // per sample: rotation (x y z w) and translation, from the rest pose
    }

    /// <summary>
    /// Accessories that move by themselves: an Animator of their own, below the avatar, playing a looping clip.
    /// VRChat just runs it; the game has no such component, so the loop is sampled here as rigid moves in the space
    /// of the avatar root (u2r_loop_motion.py carries them to the exported vertices).
    /// </summary>
    internal static class Vrc2GtavLoopMotion
    {
        private const float SamplesPerSecond = 15f;

        public static Vrc2GtavLoopMotionInfo[] Sample(Renderer rend, Transform avatarRoot)
        {
            var found = new List<Vrc2GtavLoopMotionInfo>();
            Animator owner = OwnerOf(rend.transform, avatarRoot);
            AnimationClip clip = owner != null ? LoopClipOf(owner) : null;
            if (clip == null) return found.ToArray();

            var targets = new List<Transform>();
            foreach (EditorCurveBinding binding in AnimationUtility.GetCurveBindings(clip))
            {
                if (binding.type != typeof(Transform)) continue;
                Transform target = owner.transform.Find(binding.path);
                if (target != null && !targets.Contains(target)) targets.Add(target);
            }

            var skinned = rend as SkinnedMeshRenderer;
            Transform[] bones = skinned != null ? skinned.bones : new Transform[0];
            // The closest animated parent of the object moves all of it; otherwise only the bones below a target do
            Transform whole = Closest(rend.transform, targets);
            var parts = new Dictionary<Transform, List<string>>();
            if (whole != null) parts[whole] = new List<string>();
            else
            {
                foreach (Transform bone in bones)
                {
                    Transform mover = bone != null ? Closest(bone, targets) : null;
                    if (mover == null) continue;
                    if (!parts.ContainsKey(mover)) parts[mover] = new List<string>();
                    parts[mover].Add(bone.name);
                }
            }
            foreach (KeyValuePair<Transform, List<string>> part in parts)
                found.Add(SamplePart(owner, clip, part.Key, part.Value, avatarRoot));
            return found.ToArray();
        }

        // Box of the mesh as it stands in the scene, in avatar space: what the build measures its vertices against
        public static void RestBox(Renderer rend, Transform avatarRoot, out Vector3 center, out Vector3 size)
        {
            Mesh mesh = null;
            Matrix4x4 toWorld = rend.transform.localToWorldMatrix;
            Mesh baked = null;
            var skinned = rend as SkinnedMeshRenderer;
            if (skinned != null)
            {
                baked = new Mesh();
                skinned.BakeMesh(baked, true);
                mesh = baked;
                toWorld = Matrix4x4.TRS(rend.transform.position, rend.transform.rotation, Vector3.one);
            }
            else
            {
                MeshFilter filter = rend.GetComponent<MeshFilter>();
                if (filter != null) mesh = filter.sharedMesh;
            }
            Matrix4x4 toAvatar = avatarRoot.worldToLocalMatrix * toWorld;
            Vector3[] points = mesh != null ? mesh.vertices : new Vector3[0];
            var box = new Bounds(points.Length > 0 ? toAvatar.MultiplyPoint3x4(points[0]) : Vector3.zero, Vector3.zero);
            foreach (Vector3 point in points) box.Encapsulate(toAvatar.MultiplyPoint3x4(point));
            center = box.center;
            size = box.size;
            if (baked != null) UnityEngine.Object.DestroyImmediate(baked);
        }

        private static Animator OwnerOf(Transform node, Transform avatarRoot)
        {
            for (Transform step = node; step != null && step != avatarRoot; step = step.parent)
            {
                Animator animator = step.GetComponent<Animator>();
                if (animator != null && animator.enabled && animator.runtimeAnimatorController != null) return animator;
            }
            return null;
        }

        private static AnimationClip LoopClipOf(Animator owner)
        {
            var controller = owner.runtimeAnimatorController as AnimatorController;
            if (controller == null || controller.layers.Length == 0) return null;
            AnimatorState state = controller.layers[0].stateMachine.defaultState;
            var clip = state != null ? state.motion as AnimationClip : null;
            if (clip == null || clip.length <= 0f) return null;
            return AnimationUtility.GetAnimationClipSettings(clip).loopTime ? clip : null;
        }

        private static Transform Closest(Transform node, List<Transform> targets)
        {
            for (Transform step = node; step != null; step = step.parent)
                if (targets.Contains(step)) return step;
            return null;
        }

        private static Vrc2GtavLoopMotionInfo SamplePart(Animator owner, AnimationClip clip, Transform target,
            List<string> bones, Transform avatarRoot)
        {
            Transform[] all = owner.GetComponentsInChildren<Transform>(true);
            var saved = new List<(Vector3, Quaternion, Vector3)>();
            foreach (Transform node in all) saved.Add((node.localPosition, node.localRotation, node.localScale));
            Matrix4x4 restInverse = (avatarRoot.worldToLocalMatrix * target.localToWorldMatrix).inverse;

            int count = Mathf.Clamp(Mathf.CeilToInt(clip.length * SamplesPerSecond), 8, 180);
            var values = new float[count * 7];
            for (int index = 0; index < count; index++)
            {
                clip.SampleAnimation(owner.gameObject, clip.length * index / count);
                Matrix4x4 move = avatarRoot.worldToLocalMatrix * target.localToWorldMatrix * restInverse;
                Quaternion turn = move.rotation;
                Vector4 shift = move.GetColumn(3);
                values[index * 7] = turn.x;
                values[index * 7 + 1] = turn.y;
                values[index * 7 + 2] = turn.z;
                values[index * 7 + 3] = turn.w;
                values[index * 7 + 4] = shift.x;
                values[index * 7 + 5] = shift.y;
                values[index * 7 + 6] = shift.z;
            }
            for (int index = 0; index < all.Length; index++)
            {
                all[index].localPosition = saved[index].Item1;
                all[index].localRotation = saved[index].Item2;
                all[index].localScale = saved[index].Item3;
            }
            return new Vrc2GtavLoopMotionInfo { bones = bones.ToArray(), period = clip.length, samples = values };
        }

        internal sealed class RendererSnapshotEntry
        {
            public string origName = string.Empty;
            public string meshName = string.Empty;
            public string fbxPath = string.Empty;
        }

        public static Dictionary<Renderer, RendererSnapshotEntry> SnapshotRenderers(GameObject clone)
        {
            var found = new Dictionary<Renderer, RendererSnapshotEntry>();
            if (clone == null) return found;
            foreach (Renderer rend in clone.GetComponentsInChildren<Renderer>(true))
            {
                if (rend == null) continue;
                Mesh mesh = SharedMeshOf(rend);
                found[rend] = new RendererSnapshotEntry
                {
                    origName = rend.gameObject.name,
                    meshName = mesh != null ? mesh.name : string.Empty,
                    fbxPath = mesh != null ? (AssetDatabase.GetAssetPath(mesh) ?? string.Empty) : string.Empty,
                };
            }
            return found;
        }

        public static void CollectAnimatedObjects(
            GameObject clone,
            Dictionary<Renderer, RendererSnapshotEntry> snapshot,
            out Vrc2GtavLoopObjectInfo[] loopItems,
            out Vrc2GtavToggleObjectInfo[] toggleItems)
        {
            var loops = new List<Vrc2GtavLoopObjectInfo>();
            var toggles = new List<Vrc2GtavToggleObjectInfo>();
            if (clone == null)
            {
                loopItems = loops.ToArray();
                toggleItems = toggles.ToArray();
                return;
            }
            HashSet<string> animatedTogglePaths = CollectTogglePaths(clone);
            var toggleHiddenByPath = new Dictionary<string, bool>(StringComparer.Ordinal);
            foreach (string togglePath in animatedTogglePaths)
            {
                Transform targetTf = clone.transform.Find(togglePath);
                toggleHiddenByPath[togglePath] = targetTf != null && !targetTf.gameObject.activeInHierarchy;
            }
            var seen = new HashSet<Renderer>();
            foreach (Renderer rend in clone.GetComponentsInChildren<Renderer>(true))
            {
                if (rend == null || !seen.Add(rend)) continue;
                RendererSnapshotEntry meta = null;
                if (snapshot != null) snapshot.TryGetValue(rend, out meta);
                Mesh mesh = SharedMeshOf(rend);
                string fbx = meta != null && !string.IsNullOrEmpty(meta.fbxPath)
                    ? meta.fbxPath : (mesh != null ? (AssetDatabase.GetAssetPath(mesh) ?? string.Empty) : string.Empty);
                string meshName = meta != null && !string.IsNullOrEmpty(meta.meshName)
                    ? meta.meshName : (mesh != null ? mesh.name : string.Empty);
                string origName = meta != null && !string.IsNullOrEmpty(meta.origName)
                    ? meta.origName : rend.gameObject.name;
                string path = PathOf(clone.transform, rend.transform);
                bool visible = rend.gameObject.activeInHierarchy && rend.enabled;

                Vrc2GtavLoopMotionInfo[] motions = Sample(rend, clone.transform);
                if (motions.Length > 0)
                {
                    RestBox(rend, clone.transform, out Vector3 center, out Vector3 size);
                    loops.Add(new Vrc2GtavLoopObjectInfo
                    {
                        renderer = path,
                        orig_name = origName,
                        mesh = meshName,
                        fbx = fbx,
                        center = center,
                        size = size,
                        motions = motions,
                    });
                }

                var matched = new List<string>();
                foreach (string togglePath in animatedTogglePaths)
                {
                    if (string.Equals(path, togglePath, StringComparison.Ordinal)
                        || path.StartsWith(togglePath + "/", StringComparison.Ordinal))
                        matched.Add(togglePath);
                }
                if (matched.Count > 0)
                {
                    matched.Sort(StringComparer.Ordinal);
                    var refs = new Vrc2GtavToggleRef[matched.Count];
                    for (int idx = 0; idx < matched.Count; idx++)
                    {
                        string tp = matched[idx];
                        refs[idx] = new Vrc2GtavToggleRef
                        {
                            path = tp,
                            hidden = toggleHiddenByPath.TryGetValue(tp, out bool isOff) ? isOff : !visible,
                        };
                    }
                    toggles.Add(new Vrc2GtavToggleObjectInfo
                    {
                        renderer = path,
                        orig_name = origName,
                        mesh = meshName,
                        fbx = fbx,
                        visible = visible,
                        toggles = refs,
                    });
                }
            }
            loopItems = loops.ToArray();
            toggleItems = toggles.ToArray();
        }

        private static HashSet<string> CollectTogglePaths(GameObject clone)
        {
            var paths = new HashSet<string>(StringComparer.Ordinal);
            var controllers = new HashSet<RuntimeAnimatorController>();
            foreach (Component comp in clone.GetComponentsInChildren<Component>(true))
            {
                if (comp == null || comp.GetType().Name != "VRCAvatarDescriptor") continue;
                using (var so = new SerializedObject(comp))
                {
                    SerializedProperty layers = so.FindProperty("baseAnimationLayers");
                    for (int i = 0; layers != null && layers.isArray && i < layers.arraySize; i++)
                    {
                        SerializedProperty entry = layers.GetArrayElementAtIndex(i);
                        SerializedProperty isDefault = entry.FindPropertyRelative("isDefault");
                        SerializedProperty ctrlProp = entry.FindPropertyRelative("animatorController");
                        if (ctrlProp == null || (isDefault != null && isDefault.boolValue)) continue;
                        if (ctrlProp.objectReferenceValue is RuntimeAnimatorController ctrl) controllers.Add(ctrl);
                    }
                }
            }
            foreach (RuntimeAnimatorController ctrl in controllers)
            {
                if (ctrl == null) continue;
                foreach (AnimationClip clip in ctrl.animationClips)
                {
                    if (clip == null) continue;
                    foreach (EditorCurveBinding binding in AnimationUtility.GetCurveBindings(clip))
                    {
                        if (binding.type != typeof(GameObject) || binding.propertyName != "m_IsActive") continue;
                        string norm = (binding.path ?? string.Empty).Trim('/');
                        if (!string.IsNullOrEmpty(norm)) paths.Add(norm);
                    }
                }
            }
            return paths;
        }

        private static Mesh SharedMeshOf(Renderer rend)
        {
            if (rend is SkinnedMeshRenderer smr) return smr.sharedMesh;
            MeshFilter filter = rend.GetComponent<MeshFilter>();
            return filter != null ? filter.sharedMesh : null;
        }

        private static string PathOf(Transform root, Transform node)
        {
            var parts = new List<string>();
            for (Transform cur = node; cur != null && cur != root; cur = cur.parent) parts.Add(cur.name);
            parts.Reverse();
            return string.Join("/", parts);
        }
    }

    [Serializable]
    internal sealed class Vrc2GtavToggleRef
    {
        public string path = string.Empty;
        public bool hidden;
    }

    [Serializable]
    internal sealed class Vrc2GtavToggleObjectInfo
    {
        public string renderer = string.Empty;
        public string orig_name = string.Empty;
        public string mesh = string.Empty;
        public string fbx = string.Empty;
        public bool visible = true;
        public Vrc2GtavToggleRef[] toggles = new Vrc2GtavToggleRef[0];
    }

    [Serializable]
    internal sealed class Vrc2GtavLoopObjectInfo
    {
        public string renderer = string.Empty;
        public string orig_name = string.Empty;
        public string mesh = string.Empty;
        public string fbx = string.Empty;
        public Vector3 center;
        public Vector3 size;
        public Vrc2GtavLoopMotionInfo[] motions = new Vrc2GtavLoopMotionInfo[0];
    }
}
