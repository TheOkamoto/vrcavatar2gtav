using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    /// <summary>One Unity or VRChat Constraint component exported after NDMF processing.</summary>
    [Serializable]
    internal sealed class U2RConstraintInfo
    {
        public string kind = string.Empty;            // rotation, parent, position, aim, lookat, scale
        public bool is_vrc;
        public string target = string.Empty;
        public string target_path = string.Empty;
        public string parent = string.Empty;
        public bool enabled = true;
        public bool active = true;
        public float global_weight = 1f;
        public int axes_mask = 63;                    // bits 0..2 = Pos XYZ, bits 3..5 = Rot XYZ
        public bool solve_local;
        public string[] source_names = new string[0];
        public float[] source_weights = new float[0];
        public Vector3 aim_axis = Vector3.forward;
    }

    /// <summary>Reads UnityEngine.Animations.*Constraint and VRC.SDK3.Dynamics.Constraint.* components
    /// via SerializedObject so the editor plugin needs no hard reference to the VRChat constraint assembly.</summary>
    internal static class U2RConstraintExport
    {
        private static readonly Dictionary<string, KeyValuePair<string, bool>> SupportedTypes =
            new Dictionary<string, KeyValuePair<string, bool>>(StringComparer.Ordinal)
            {
                { "RotationConstraint", new KeyValuePair<string, bool>("rotation", false) },
                { "ParentConstraint", new KeyValuePair<string, bool>("parent", false) },
                { "PositionConstraint", new KeyValuePair<string, bool>("position", false) },
                { "AimConstraint", new KeyValuePair<string, bool>("aim", false) },
                { "LookAtConstraint", new KeyValuePair<string, bool>("lookat", false) },
                { "ScaleConstraint", new KeyValuePair<string, bool>("scale", false) },
                { "VRCRotationConstraint", new KeyValuePair<string, bool>("rotation", true) },
                { "VRCParentConstraint", new KeyValuePair<string, bool>("parent", true) },
                { "VRCPositionConstraint", new KeyValuePair<string, bool>("position", true) },
                { "VRCAimConstraint", new KeyValuePair<string, bool>("aim", true) },
                { "VRCLookAtConstraint", new KeyValuePair<string, bool>("lookat", true) },
                { "VRCScaleConstraint", new KeyValuePair<string, bool>("scale", true) },
            };

        public static U2RConstraintInfo[] Collect(GameObject clone)
        {
            if (clone == null) return new U2RConstraintInfo[0];
            var rows = new List<U2RConstraintInfo>();
            foreach (Component comp in clone.GetComponentsInChildren<Component>(true))
            {
                if (comp == null || !IsActiveWithin(comp.transform, clone.transform)) continue;
                if (!SupportedTypes.TryGetValue(comp.GetType().Name, out KeyValuePair<string, bool> meta)) continue;
                U2RConstraintInfo info = meta.Value
                    ? ReadVrcConstraint(comp, meta.Key, clone.transform)
                    : ReadUnityConstraint(comp, meta.Key, clone.transform);
                if (info != null && info.source_names.Length > 0) rows.Add(info);
            }
            return rows.ToArray();
        }

        private static bool IsActiveWithin(Transform node, Transform avatarRoot)
        {
            for (Transform cur = node; cur != null && cur != avatarRoot; cur = cur.parent)
                if (!cur.gameObject.activeSelf) return false;
            return true;
        }

        private static U2RConstraintInfo ReadUnityConstraint(Component comp, string kind, Transform avatarRoot)
        {
            var so = new SerializedObject(comp);
            Transform targetTf = comp.transform;
            int posMask = (kind == "position" || kind == "parent") ? ReadAxisMask(so, "m_AffectTranslation") : 0;
            int rotMask = (kind == "rotation" || kind == "parent" || kind == "aim" || kind == "lookat")
                ? ReadAxisMask(so, "m_AffectRotation")
                : 0;
            if (kind == "aim" || kind == "lookat") rotMask = ReadAxisMask(so, "m_AffectRotation", 7);

            var srcNames = new List<string>();
            var srcWeights = new List<float>();
            SerializedProperty sources = so.FindProperty("m_Sources");
            for (int i = 0; sources != null && sources.isArray && i < sources.arraySize; i++)
            {
                SerializedProperty entry = sources.GetArrayElementAtIndex(i);
                Transform srcTf = entry.FindPropertyRelative("sourceTransform")?.objectReferenceValue as Transform;
                if (srcTf == null) continue;
                float weight = entry.FindPropertyRelative("weight")?.floatValue ?? 0f;
                srcNames.Add(srcTf.name);
                srcWeights.Add(weight);
            }

            return new U2RConstraintInfo
            {
                kind = kind,
                is_vrc = false,
                target = targetTf.name,
                target_path = PathOf(targetTf, avatarRoot),
                parent = targetTf.parent != null ? targetTf.parent.name : string.Empty,
                enabled = !(comp is Behaviour beh) || beh.enabled,
                active = (so.FindProperty("m_Active") ?? so.FindProperty("m_IsContraintActive"))?.boolValue ?? true,
                global_weight = so.FindProperty("m_Weight")?.floatValue ?? 1f,
                axes_mask = posMask | (rotMask << 3),
                solve_local = false,
                source_names = srcNames.ToArray(),
                source_weights = srcWeights.ToArray(),
                aim_axis = kind == "aim"
                    ? (so.FindProperty("m_AimVector")?.vector3Value ?? Vector3.forward)
                    : Vector3.forward,
            };
        }

        private static U2RConstraintInfo ReadVrcConstraint(Component comp, string kind, Transform avatarRoot)
        {
            var so = new SerializedObject(comp);
            Transform targetTf = (so.FindProperty("TargetTransform")?.objectReferenceValue as Transform) ?? comp.transform;
            int posMask = (kind == "position" || kind == "parent") ? ReadAxisMask(so, "AffectsPosition") : 0;
            int rotMask = (kind == "rotation" || kind == "parent" || kind == "aim" || kind == "lookat")
                ? ReadAxisMask(so, "AffectsRotation")
                : 0;

            var srcNames = new List<string>();
            var srcWeights = new List<float>();
            SerializedProperty sources = so.FindProperty("Sources");
            if (sources != null)
            {
                for (int i = 0; i < 16; i++)
                {
                    CollectVrcSource(sources.FindPropertyRelative("source" + i), srcNames, srcWeights);
                }
                SerializedProperty overflow = sources.FindPropertyRelative("overflowList");
                for (int i = 0; overflow != null && overflow.isArray && i < overflow.arraySize; i++)
                {
                    CollectVrcSource(overflow.GetArrayElementAtIndex(i), srcNames, srcWeights);
                }
            }

            return new U2RConstraintInfo
            {
                kind = kind,
                is_vrc = true,
                target = targetTf.name,
                target_path = PathOf(targetTf, avatarRoot),
                parent = targetTf.parent != null ? targetTf.parent.name : string.Empty,
                enabled = !(comp is Behaviour beh) || beh.enabled,
                active = so.FindProperty("IsActive")?.boolValue ?? true,
                global_weight = so.FindProperty("GlobalWeight")?.floatValue ?? 1f,
                axes_mask = posMask | (rotMask << 3),
                solve_local = so.FindProperty("SolveInLocalSpace")?.boolValue ?? false,
                source_names = srcNames.ToArray(),
                source_weights = srcWeights.ToArray(),
                aim_axis = kind == "aim"
                    ? (so.FindProperty("AimAxis")?.vector3Value ?? Vector3.forward)
                    : Vector3.forward,
            };
        }

        private static void CollectVrcSource(SerializedProperty entry, List<string> names, List<float> weights)
        {
            if (entry == null) return;
            Transform srcTf = entry.FindPropertyRelative("SourceTransform")?.objectReferenceValue as Transform;
            if (srcTf == null) return;
            float weight = entry.FindPropertyRelative("Weight")?.floatValue ?? 0f;
            names.Add(srcTf.name);
            weights.Add(weight);
        }

        private static int ReadAxisMask(SerializedObject so, string prefix, int fallback = 7)
        {
            SerializedProperty propX = so.FindProperty(prefix + "X");
            SerializedProperty propY = so.FindProperty(prefix + "Y");
            SerializedProperty propZ = so.FindProperty(prefix + "Z");
            if (propX == null && propY == null && propZ == null) return fallback;
            int mask = 0;
            if (propX == null || propX.boolValue) mask |= 1;
            if (propY == null || propY.boolValue) mask |= 2;
            if (propZ == null || propZ.boolValue) mask |= 4;
            return mask;
        }

        private static string PathOf(Transform node, Transform root)
        {
            var parts = new List<string>();
            for (Transform cur = node; cur != null && cur != root; cur = cur.parent)
            {
                parts.Add(cur.name);
            }
            parts.Reverse();
            return string.Join("/", parts);
        }
    }
}
