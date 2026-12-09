using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEditor;

namespace Vrc2Gtav.Editor
{
    /// <summary>One VRCPhysBoneCollider of the (NDMF-processed) avatar, placed against the humanoid bone it hangs from.
    /// Lengths are world metres of the Unity scene; vectors are in that bone's orientation.</summary>
    [Serializable]
    internal sealed class U2RColliderInfo
    {
        public string key = string.Empty;             // unique: transform path + "#" + index among the colliders of that object
        public string path = string.Empty;
        public string anchor = string.Empty;
        public string human_bone = string.Empty;
        public string[] joint_names = new string[0];
        public Vector3[] joint_points = new Vector3[0];
        public int shape;                             // 0 sphere, 1 capsule, 2 plane
        public float radius;
        public float height;
        public Vector3 position;                      // centre of the shape
        public Vector3 axis;                          // its local Y: the capsule's long axis, the plane's normal
        public bool inside;                           // keeps the bones inside the shape instead of outside
        public bool bones_as_spheres;
    }

    /// <summary>A VRCPhysBone that has colliders: which ones, and how it collides. `root` is the name of the PhysBone's
    /// root transform, the same name the extracted chain carries.</summary>
    [Serializable]
    internal sealed class U2RColliderLink
    {
        public string root = string.Empty;
        public string root_path = string.Empty;
        public string[] bones = new string[0];        // names of the root transform and everything below it: the chain of the game is matched by them
        public string[] colliders = new string[0];    // keys of U2RColliderInfo
        public bool allow_collision = true;
        public float radius;                          // world metres
        public float[] radius_curve = new float[0];   // multiplier along the chain, evenly spaced samples (empty: constant)
    }

    /// <summary>Collider export of the NDMF-processed avatar. The VRChat components are read by their serialized fields, so the
    /// plugin does not need a reference to the VRChat SDK assemblies.</summary>
    internal static class U2RColliderExport
    {
        private const int CurveSamples = 8;

        public static void Collect(GameObject clone, out U2RColliderInfo[] colliders, out U2RColliderLink[] links)
        {
            colliders = new U2RColliderInfo[0];
            links = new U2RColliderLink[0];
            Animator animator = clone.GetComponent<Animator>();
            if (animator == null || !animator.isHuman)
            {
                Debug.Log("[Vrc2Gtav] PhysBone colliders: the avatar has no humanoid Animator, none exported.");
                return;
            }
            Transform hips = animator.GetBoneTransform(HumanBodyBones.Hips);
            if (hips == null) return;
            var humanBones = new Dictionary<Transform, HumanBodyBones>();
            for (int bone = 0; bone < (int)HumanBodyBones.LastBone; bone++)
            {
                Transform found = animator.GetBoneTransform((HumanBodyBones)bone);
                if (found != null) humanBones[found] = (HumanBodyBones)bone;
            }

            var infoByComponent = new Dictionary<Component, U2RColliderInfo>();
            var rows = new List<U2RColliderInfo>();
            var linkRows = new List<U2RColliderLink>();
            var perObject = new Dictionary<Transform, int>();
            foreach (Component comp in clone.GetComponentsInChildren<Component>(true))
            {
                if (comp == null || comp.GetType().Name != "VRCPhysBoneCollider") continue;
                var serialized = new SerializedObject(comp);
                Transform root = ReadTransform(serialized, "rootTransform") ?? comp.transform;
                Transform anchor = comp.transform;
                while (anchor != null && !humanBones.ContainsKey(anchor)) anchor = anchor.parent;
                if (anchor == null) anchor = hips;
                perObject.TryGetValue(comp.transform, out int ordinal);
                perObject[comp.transform] = ordinal + 1;
                Vector3 lossy = root.lossyScale;
                float scale = Mathf.Max(Mathf.Abs(lossy.x), Mathf.Max(Mathf.Abs(lossy.y), Mathf.Abs(lossy.z)));
                Vector3 centre = root.TransformPoint(ReadVector(serialized, "position"));
                Quaternion turn = root.rotation * ReadQuaternion(serialized, "rotation");
                Quaternion toAnchor = Quaternion.Inverse(anchor.rotation);
                var info = new U2RColliderInfo
                {
                    path = PathOf(comp.transform, clone.transform),
                    anchor = anchor.name,
                    human_bone = humanBones[anchor].ToString(),
                    shape = ReadInt(serialized, "shapeType", 0),
                    radius = ReadFloat(serialized, "radius", 0.5f) * scale,
                    height = ReadFloat(serialized, "height", 2f) * scale,
                    position = toAnchor * (centre - anchor.position),
                    axis = toAnchor * (turn * Vector3.up),
                    inside = ReadInt(serialized, "insideBounds", 0) != 0,
                    bones_as_spheres = ReadInt(serialized, "bonesAsSpheres", 0) != 0,
                };
                info.key = info.path + "#" + ordinal;
                DescribeAnchorFrame(anchor, humanBones, info);
                infoByComponent[comp] = info;
                rows.Add(info);
            }
            Debug.Log("[Vrc2Gtav] PhysBone colliders found: " + rows.Count);
            if (rows.Count == 0) return;

            foreach (Component comp in clone.GetComponentsInChildren<Component>(true))
            {
                if (comp == null || comp.GetType().Name != "VRCPhysBone") continue;
                var serialized = new SerializedObject(comp);
                SerializedProperty list = serialized.FindProperty("colliders");
                if (list == null || !list.isArray || list.arraySize == 0) continue;
                var keys = new List<string>();
                for (int index = 0; index < list.arraySize; index++)
                {
                    var target = list.GetArrayElementAtIndex(index).objectReferenceValue as Component;
                    if (target != null && infoByComponent.TryGetValue(target, out U2RColliderInfo hit)) keys.Add(hit.key);
                }
                if (keys.Count == 0) continue;
                Transform root = ReadTransform(serialized, "rootTransform") ?? comp.transform;
                Vector3 lossy = root.lossyScale;
                float scale = Mathf.Max(Mathf.Abs(lossy.x), Mathf.Max(Mathf.Abs(lossy.y), Mathf.Abs(lossy.z)));
                int allow = ReadInt(serialized, "allowCollision", 1);       // 0 false, 1 true, 2 other (the collision filter decides)
                bool allowed = allow == 1 || (allow == 2 && ReadInt(serialized, "collisionFilter.allowSelf", 1) != 0);
                var link = new U2RColliderLink
                {
                    root = root.name,
                    root_path = PathOf(root, clone.transform),
                    bones = BoneNames(root),
                    colliders = keys.ToArray(),
                    allow_collision = allowed,
                    radius = ReadFloat(serialized, "radius", 0f) * scale,
                };
                SerializedProperty curve = serialized.FindProperty("radiusCurve");
                AnimationCurve sampled = curve != null && curve.propertyType == SerializedPropertyType.AnimationCurve ? curve.animationCurveValue : null;
                if (sampled != null && sampled.length > 0)
                {
                    link.radius_curve = new float[CurveSamples];
                    for (int index = 0; index < CurveSamples; index++) link.radius_curve[index] = sampled.Evaluate(index / (CurveSamples - 1f));
                }
                linkRows.Add(link);
            }
            Debug.Log("[Vrc2Gtav] PhysBone collider links: " + linkRows.Count);
            colliders = rows.ToArray();
            links = linkRows.ToArray();
        }

        /// <summary>Joints that keep their place in the anchor's frame whatever the pose (its humanoid children); the builder
        /// finds the same joints in Blender and gets the anchor's orientation there without assuming an axis convention.</summary>
        private static void DescribeAnchorFrame(Transform anchor, Dictionary<Transform, HumanBodyBones> humanBones, U2RColliderInfo info)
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

        private static string[] BoneNames(Transform root)
        {
            var names = new List<string>();
            foreach (Transform node in root.GetComponentsInChildren<Transform>(true))
            {
                names.Add(node.name);
                if (names.Count >= 512) break;
            }
            return names.ToArray();
        }

        private static string PathOf(Transform node, Transform root)
        {
            string path = node.name;
            for (Transform parent = node.parent; parent != null && parent != root; parent = parent.parent) path = parent.name + "/" + path;
            return path;
        }

        private static Transform ReadTransform(SerializedObject serialized, string field)
        {
            SerializedProperty property = serialized.FindProperty(field);
            return property != null ? property.objectReferenceValue as Transform : null;
        }

        private static int ReadInt(SerializedObject serialized, string field, int fallback)
        {
            SerializedProperty property = serialized.FindProperty(field);
            if (property == null) return fallback;
            return property.propertyType == SerializedPropertyType.Boolean ? (property.boolValue ? 1 : 0) : property.intValue;
        }

        private static float ReadFloat(SerializedObject serialized, string field, float fallback)
        {
            SerializedProperty property = serialized.FindProperty(field);
            return property != null && property.propertyType == SerializedPropertyType.Float ? property.floatValue : fallback;
        }

        private static Vector3 ReadVector(SerializedObject serialized, string field)
        {
            SerializedProperty property = serialized.FindProperty(field);
            return property != null && property.propertyType == SerializedPropertyType.Vector3 ? property.vector3Value : Vector3.zero;
        }

        private static Quaternion ReadQuaternion(SerializedObject serialized, string field)
        {
            SerializedProperty property = serialized.FindProperty(field);
            return property != null && property.propertyType == SerializedPropertyType.Quaternion ? property.quaternionValue : Quaternion.identity;
        }
    }
}
