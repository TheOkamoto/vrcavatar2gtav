using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEditor;
using UnityEngine;
using UnityEngine.Animations;
using UnityEngine.Playables;

namespace Vrc2Gtav.Editor
{
    /// <summary>A clip of the baked Action controller, with the identity the Python side reads it under.</summary>
    internal struct Vrc2GtavPoseClipRef
    {
        public AnimationClip clip;
        public string guid;    // empty: generated clip, stored inside the exported controller file
        public long fileId;
    }

    /// <summary>
    /// Lets Unity itself play every humanoid clip of the Action layer on the avatar and records what the bones did, so the game
    /// shows the same pose as VRChat (no re-implementation of the muscle system). Each frame holds, per bone of the 21-bone
    /// game table, the rotation away from the T-pose in character axes, relative to the parent slot, plus the hips offset as a
    /// fraction of the hips height. The file ("U2RP") is wrapped into the game's pose pack by animator_pose_layer.py.
    /// </summary>
    internal static class Vrc2GtavPoseExport
    {
        private const float SampleRate = 20f;
        private const int MaxFrames = 2400;
        private const int SlotCount = 21;

        // Same order and parents as HUMANOID_BONE_TABLE in animator_pose_layer.py (Spine0 is half of the Unity spine bend)
        private static readonly HumanBodyBones[] SlotBones =
        {
            HumanBodyBones.Hips, HumanBodyBones.Spine, HumanBodyBones.Spine, HumanBodyBones.Chest, HumanBodyBones.UpperChest,
            HumanBodyBones.Neck, HumanBodyBones.Head,
            HumanBodyBones.LeftShoulder, HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand,
            HumanBodyBones.RightShoulder, HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand,
            HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot,
            HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot,
        };

        private static readonly int[] ParentSlots = { -1, 0, 1, 2, 3, 4, 5, 4, 7, 8, 9, 4, 11, 12, 13, 0, 15, 16, 0, 18, 19 };

        /// <summary>Samples the clips on `clone` (it is left posed: call it last) and returns the file written, or "".</summary>
        public static string Export(GameObject clone, List<Vrc2GtavPoseClipRef> refs, string outFile)
        {
            Animator animator = clone != null ? clone.GetComponent<Animator>() : null;
            if (animator == null || animator.avatar == null || !animator.isHuman || refs == null || refs.Count == 0) return string.Empty;
            Transform root = animator.transform;
            var bones = new Transform[SlotCount];
            for (int slot = 0; slot < SlotCount; slot++) bones[slot] = animator.GetBoneTransform(SlotBones[slot]);
            if (bones[0] == null) return string.Empty;

            animator.runtimeAnimatorController = null;
            animator.applyRootMotion = false;
            ApplyTPose(animator);
            var restInverse = new Quaternion[SlotCount];
            for (int slot = 0; slot < SlotCount; slot++)
                restInverse[slot] = bones[slot] != null ? Quaternion.Inverse(Quaternion.Inverse(root.rotation) * bones[slot].rotation) : Quaternion.identity;
            Vector3 restHips = root.InverseTransformPoint(bones[0].position);
            float hipsHeight = Mathf.Max(0.01f, Mathf.Abs(restHips.y));
            StripToSkeleton(animator);
            animator.enabled = true;
            animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;  // nothing is ever visible here: bones must still move
            animator.Rebind();

            var body = new MemoryStream();
            var writer = new BinaryWriter(body);
            var done = new HashSet<string>();
            var payloads = new Dictionary<string, byte[]>();  // avatars often carry dozens of copies of the same clip
            int count = 0;
            try
            {
                foreach (Vrc2GtavPoseClipRef item in refs)
                {
                    if (item.clip == null || !item.clip.isHumanMotion || !done.Add(item.guid + ":" + item.fileId)) continue;
                    int mask;
                    bool hasRootPos;
                    ReadCurveInfo(item.clip, out mask, out hasRootPos);
                    if (mask == 0) continue;
                    string content = ContentKey(item.clip);
                    byte[] payload;
                    if (!payloads.TryGetValue(content, out payload))
                    {
                        EditorUtility.DisplayProgressBar("VRC2GTAV", "Poses: " + item.clip.name, 0.5f);
                        payload = SampleClip(item.clip, animator, bones, restInverse, restHips, hipsHeight);
                        payloads[content] = payload;
                    }
                    WriteClip(writer, item, mask, hasRootPos, payload);
                    count++;
                }
            }
            finally
            {
                EditorUtility.ClearProgressBar();
            }
            if (count == 0) return string.Empty;
            writer.Flush();
            Directory.CreateDirectory(Path.GetDirectoryName(outFile) ?? string.Empty);
            using (var stream = new FileStream(outFile, FileMode.Create, FileAccess.Write))
            using (var header = new BinaryWriter(stream))
            {
                header.Write(Encoding.ASCII.GetBytes("U2RP"));
                header.Write(1);
                header.Write(count);
                header.Write(body.ToArray());
            }
            Debug.Log("[Vrc2Gtav] Sampled " + count + " humanoid clip(s) for the game (" + payloads.Count + " distinct)");
            return outFile;
        }

        /// <summary>The T-pose Unity's humanoid rig was configured with: the zero of every rotation written here.</summary>
        private static void ApplyTPose(Animator animator)
        {
            var needed = new HashSet<Transform>();
            for (HumanBodyBones bone = HumanBodyBones.Hips; bone < HumanBodyBones.LastBone; bone++)
                for (Transform node = animator.GetBoneTransform(bone); node != null && node != animator.transform; node = node.parent)
                    needed.Add(node);
            var byName = new Dictionary<string, SkeletonBone>();
            foreach (SkeletonBone entry in animator.avatar.humanDescription.skeleton)
                if (!byName.ContainsKey(entry.name)) byName[entry.name] = entry;
            foreach (Transform node in animator.GetComponentsInChildren<Transform>(true))  // parents come before children
            {
                SkeletonBone entry;
                if (!needed.Contains(node) || !byName.TryGetValue(node.name, out entry)) continue;
                node.localPosition = entry.position;
                node.localRotation = entry.rotation;
            }
        }

        /// <summary>Deletes everything that is not a humanoid bone or one of its parents (the clone is thrown away anyway).</summary>
        private static void StripToSkeleton(Animator animator)
        {
            var keep = new HashSet<Transform> { animator.transform };
            for (HumanBodyBones bone = HumanBodyBones.Hips; bone < HumanBodyBones.LastBone; bone++)
                for (Transform node = animator.GetBoneTransform(bone); node != null && keep.Add(node); node = node.parent) { }
            var extras = new List<GameObject>();
            foreach (Transform node in animator.GetComponentsInChildren<Transform>(true))
                if (!keep.Contains(node) && keep.Contains(node.parent)) extras.Add(node.gameObject);
            foreach (GameObject extra in extras) UnityEngine.Object.DestroyImmediate(extra);
        }

        /// <summary>Two clips with the same curves and timing produce the same poses.</summary>
        private static string ContentKey(AnimationClip clip)
        {
            var hash = new Hash128();
            var settings = AnimationUtility.GetAnimationClipSettings(clip);
            hash.Append(clip.length);
            hash.Append(settings.mirror ? 1 : 0);
            hash.Append(settings.cycleOffset);
            hash.Append((settings.keepOriginalOrientation ? 1 : 0) | (settings.keepOriginalPositionY ? 2 : 0)
                | (settings.keepOriginalPositionXZ ? 4 : 0) | (settings.heightFromFeet ? 8 : 0));
            hash.Append(settings.level);
            hash.Append(settings.orientationOffsetY);
            foreach (EditorCurveBinding binding in AnimationUtility.GetCurveBindings(clip))
            {
                if (binding.type != typeof(Animator)) continue;
                hash.Append(binding.propertyName);
                foreach (Keyframe key in AnimationUtility.GetEditorCurve(clip, binding).keys)
                {
                    hash.Append(key.time);
                    hash.Append(key.value);
                    hash.Append(key.inTangent);
                    hash.Append(key.outTangent);
                }
            }
            return hash.ToString();
        }

        /// <summary>Which of the 21 slots the clip animates, and whether it moves the body.</summary>
        private static void ReadCurveInfo(AnimationClip clip, out int mask, out bool hasRootPos)
        {
            mask = 0;
            hasRootPos = false;
            foreach (EditorCurveBinding binding in AnimationUtility.GetCurveBindings(clip))
            {
                if (binding.type != typeof(Animator)) continue;
                string name = binding.propertyName;
                if (name.StartsWith("RootT.", StringComparison.Ordinal)) { hasRootPos = true; mask |= 1; }
                else if (name.StartsWith("RootQ.", StringComparison.Ordinal)) mask |= 1;
                else if (name.StartsWith("Spine ", StringComparison.Ordinal)) mask |= (1 << 1) | (1 << 2);
                else if (name.StartsWith("Chest ", StringComparison.Ordinal)) mask |= 1 << 3;
                else if (name.StartsWith("UpperChest ", StringComparison.Ordinal)) mask |= 1 << 4;
                else if (name.StartsWith("Neck ", StringComparison.Ordinal)) mask |= 1 << 5;
                else if (name.StartsWith("Head ", StringComparison.Ordinal)) mask |= 1 << 6;
                else mask |= LimbBit(name, "Left ", 7, 15) | LimbBit(name, "Right ", 11, 18);
            }
        }

        private static int LimbBit(string name, string side, int armSlot, int legSlot)
        {
            if (!name.StartsWith(side, StringComparison.Ordinal)) return 0;
            string rest = name.Substring(side.Length);
            if (rest.StartsWith("Shoulder ", StringComparison.Ordinal)) return 1 << armSlot;
            if (rest.StartsWith("Arm ", StringComparison.Ordinal)) return 1 << (armSlot + 1);
            if (rest.StartsWith("Forearm ", StringComparison.Ordinal)) return 1 << (armSlot + 2);
            if (rest.StartsWith("Hand ", StringComparison.Ordinal)) return 1 << (armSlot + 3);
            if (rest.StartsWith("Upper Leg ", StringComparison.Ordinal)) return 1 << legSlot;
            if (rest.StartsWith("Lower Leg ", StringComparison.Ordinal)) return 1 << (legSlot + 1);
            if (rest.StartsWith("Foot ", StringComparison.Ordinal)) return 1 << (legSlot + 2);
            return 0;
        }

        private static int FrameCount(float duration)
        {
            return duration <= 1e-4f ? 1 : Mathf.Min(MaxFrames, Mathf.Max(2, Mathf.RoundToInt(duration * SampleRate) + 1));
        }

        private static void WriteClip(BinaryWriter writer, Vrc2GtavPoseClipRef item, int mask, bool hasRootPos, byte[] payload)
        {
            float duration = item.clip.length;
            int frames = FrameCount(duration);
            WriteText(writer, item.guid);
            writer.Write(item.fileId);
            WriteText(writer, item.clip.name);
            writer.Write(duration);
            writer.Write(frames > 1 && duration > 0f ? (frames - 1) / duration : 1f);
            writer.Write((AnimationUtility.GetAnimationClipSettings(item.clip).loopTime ? 1 : 0) | (hasRootPos ? 2 : 0));
            writer.Write(mask);
            writer.Write(frames);
            writer.Write(payload);
        }

        private static byte[] SampleClip(AnimationClip source, Animator animator, Transform[] bones, Quaternion[] restInverse,
            Vector3 restHips, float hipsHeight)
        {
            float duration = source.length;
            int frames = FrameCount(duration);

            // "Bake Into Pose" on a copy: the whole body motion lands on the hips instead of being dropped as root motion.
            // The clip's "Based Upon" choices (original, feet, center of mass) stay as authored: overriding them moved
            // clips that stand on their feet below the floor
            AnimationClip clip = UnityEngine.Object.Instantiate(source);
            AnimationClipSettings settings = AnimationUtility.GetAnimationClipSettings(clip);
            settings.loopBlendOrientation = true;
            settings.loopBlendPositionY = true;
            settings.loopBlendPositionXZ = true;
            AnimationUtility.SetAnimationClipSettings(clip, settings);

            PlayableGraph graph = PlayableGraph.Create("U2RPose");
            var payload = new MemoryStream(frames * (12 + SlotCount * 8));
            var data = new BinaryWriter(payload);
            try
            {
                graph.SetTimeUpdateMode(DirectorUpdateMode.Manual);
                AnimationPlayableOutput output = AnimationPlayableOutput.Create(graph, "U2RPoseOut", animator);
                AnimationClipPlayable playable = AnimationClipPlayable.Create(graph, clip);
                playable.SetApplyFootIK(false);
                output.SetSourcePlayable(playable);
                Transform root = animator.transform;
                var delta = new Quaternion[SlotCount];
                Quaternion unyaw = Quaternion.identity;
                Vector3 startHips = Vector3.zero;
                for (int frame = 0; frame < frames; frame++)
                {
                    // evaluated directly: AnimationMode would record every property of the avatar on each of these frames
                    playable.SetTime(frames > 1 ? duration * frame / (frames - 1) : 0f);
                    graph.Evaluate(0f);
                    ReadDeltas(root, bones, restInverse, delta);
                    Vector3 hips = root.InverseTransformPoint(bones[0].position);
                    if (frame == 0)
                    {
                        Vector3 facing = delta[0] * Vector3.forward;  // every dance starts facing where the character faces
                        if (new Vector2(facing.x, facing.z).magnitude > 0.3f)
                            unyaw = Quaternion.Euler(0f, -Mathf.Atan2(facing.x, facing.z) * Mathf.Rad2Deg, 0f);
                        startHips = hips;
                    }
                    Vector3 travel = unyaw * new Vector3(hips.x - startHips.x, 0f, hips.z - startHips.z) / hipsHeight;
                    data.Write(Mathf.Clamp(travel.x, -0.85f, 0.85f));
                    data.Write(Mathf.Clamp((hips.y - restHips.y) / hipsHeight, -1.1f, 1f));
                    data.Write(Mathf.Clamp(travel.z, -0.85f, 0.85f));
                    for (int slot = 0; slot < SlotCount; slot++)
                    {
                        int parent = ParentSlots[slot];
                        WriteQuat(data, parent < 0 ? unyaw * delta[slot] : Quaternion.Inverse(delta[parent]) * delta[slot]);
                    }
                }
            }
            finally
            {
                graph.Destroy();
                UnityEngine.Object.DestroyImmediate(clip);
            }
            data.Flush();
            return payload.ToArray();
        }

        /// <summary>Rotation of every slot away from the T-pose, in the avatar's axes. A missing bone follows its parent.</summary>
        private static void ReadDeltas(Transform root, Transform[] bones, Quaternion[] restInverse, Quaternion[] delta)
        {
            Quaternion rootInverse = Quaternion.Inverse(root.rotation);
            for (int slot = 0; slot < SlotCount; slot++)
            {
                if (bones[slot] != null) delta[slot] = rootInverse * bones[slot].rotation * restInverse[slot];
                else delta[slot] = ParentSlots[slot] >= 0 ? delta[ParentSlots[slot]] : Quaternion.identity;
            }
            delta[1] = Quaternion.Slerp(delta[0], delta[2], 0.5f);  // Spine0 takes half of the way from hips to spine
            if (bones[5] == null && bones[6] != null) delta[5] = Quaternion.Slerp(delta[4], delta[6], 0.5f);
        }

        private static void WriteQuat(BinaryWriter data, Quaternion value)
        {
            float sign = value.w < 0f ? -1f : 1f;
            value.Normalize();
            data.Write((short)Mathf.Clamp(Mathf.RoundToInt(sign * value.x * 32767f), -32767, 32767));
            data.Write((short)Mathf.Clamp(Mathf.RoundToInt(sign * value.y * 32767f), -32767, 32767));
            data.Write((short)Mathf.Clamp(Mathf.RoundToInt(sign * value.z * 32767f), -32767, 32767));
            data.Write((short)Mathf.Clamp(Mathf.RoundToInt(sign * value.w * 32767f), -32767, 32767));
        }

        private static void WriteText(BinaryWriter writer, string text)
        {
            byte[] bytes = Encoding.UTF8.GetBytes(text ?? string.Empty);
            writer.Write(bytes.Length);
            writer.Write(bytes);
        }
    }
}
