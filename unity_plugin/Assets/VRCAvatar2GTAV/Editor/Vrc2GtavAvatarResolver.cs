using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Vrc2Gtav.Editor
{
    internal enum AvatarSourceKind
    {
        None = 0,
        SceneGameObject = 1,
        PrefabAsset = 2,
        ArchiveOrFile = 3
    }

    internal sealed class ResolvedAvatarSource
    {
        public AvatarSourceKind Kind = AvatarSourceKind.None;
        public string AvatarName = string.Empty;
        public string SourcePath = string.Empty;
        public string SceneAssetPath = string.Empty;
        public bool IsSceneDirty;
        public UnityEngine.Object ObjectRef;

        public bool IsValid =>
            Kind != AvatarSourceKind.None
            && !string.IsNullOrWhiteSpace(SourcePath)
            && (File.Exists(SourcePath) || Directory.Exists(SourcePath));
    }

    internal static class Vrc2GtavAvatarResolver
    {
        private static readonly HashSet<string> SupportedExtensions = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".zip",
            ".unitypackage",
            ".prefab",
            ".unity"
        };

        public static ResolvedAvatarSource ResolveObject(UnityEngine.Object obj)
        {
            if (obj == null) return new ResolvedAvatarSource();

            if (obj is GameObject go)
            {
                if (EditorUtility.IsPersistent(go))
                {
                    string assetPath = AssetDatabase.GetAssetPath(go);
                    string fullPath = ToAbsoluteProjectPath(assetPath);
                    return new ResolvedAvatarSource
                    {
                        Kind = AvatarSourceKind.PrefabAsset,
                        AvatarName = go.name,
                        SourcePath = fullPath,
                        ObjectRef = go
                    };
                }

                GameObject rootAvatar = WalkToAvatarRoot(go);
                Scene scene = rootAvatar.scene;
                string sceneFullPath = ToAbsoluteProjectPath(scene.path);
                return new ResolvedAvatarSource
                {
                    Kind = AvatarSourceKind.SceneGameObject,
                    AvatarName = rootAvatar.name,
                    SourcePath = sceneFullPath,
                    SceneAssetPath = scene.path,
                    IsSceneDirty = scene.isDirty,
                    ObjectRef = rootAvatar
                };
            }

            if (obj is SceneAsset sceneAsset)
            {
                string assetPath = AssetDatabase.GetAssetPath(sceneAsset);
                return new ResolvedAvatarSource
                {
                    Kind = AvatarSourceKind.ArchiveOrFile,
                    AvatarName = string.Empty,
                    SourcePath = ToAbsoluteProjectPath(assetPath),
                    SceneAssetPath = assetPath,
                    ObjectRef = sceneAsset
                };
            }

            string otherPath = AssetDatabase.GetAssetPath(obj);
            if (!string.IsNullOrEmpty(otherPath))
            {
                return ResolveExternalPath(ToAbsoluteProjectPath(otherPath));
            }

            return new ResolvedAvatarSource();
        }

        public static ResolvedAvatarSource ResolveExternalPath(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return new ResolvedAvatarSource();
            string fullPath = Path.GetFullPath(path);

            if (fullPath.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase) && File.Exists(fullPath))
            {
                GameObject loaded = TryLoadAssetAtDiskPath<GameObject>(fullPath);
                return new ResolvedAvatarSource
                {
                    Kind = AvatarSourceKind.PrefabAsset,
                    AvatarName = loaded != null ? loaded.name : Path.GetFileNameWithoutExtension(fullPath),
                    SourcePath = fullPath,
                    ObjectRef = loaded
                };
            }

            if (fullPath.EndsWith(".unity", StringComparison.OrdinalIgnoreCase) && File.Exists(fullPath))
            {
                SceneAsset loadedScene = TryLoadAssetAtDiskPath<SceneAsset>(fullPath);
                return new ResolvedAvatarSource
                {
                    Kind = AvatarSourceKind.ArchiveOrFile,
                    AvatarName = Path.GetFileNameWithoutExtension(fullPath),
                    SourcePath = fullPath,
                    SceneAssetPath = ToAssetRelativePath(fullPath),
                    ObjectRef = loadedScene
                };
            }

            string ext = Path.GetExtension(fullPath);
            if (Directory.Exists(fullPath) || (File.Exists(fullPath) && SupportedExtensions.Contains(ext)))
            {
                return new ResolvedAvatarSource
                {
                    Kind = AvatarSourceKind.ArchiveOrFile,
                    AvatarName = Path.GetFileNameWithoutExtension(fullPath),
                    SourcePath = fullPath
                };
            }

            return new ResolvedAvatarSource();
        }

        public static bool CanAcceptDrag(UnityEngine.Object[] refs, string[] paths)
        {
            if (refs != null)
            {
                for (int i = 0; i < refs.Length; i++)
                {
                    if (refs[i] is GameObject || refs[i] is SceneAsset) return true;
                    string assetPath = AssetDatabase.GetAssetPath(refs[i]);
                    if (!string.IsNullOrEmpty(assetPath) && SupportedExtensions.Contains(Path.GetExtension(assetPath)))
                    {
                        return true;
                    }
                }
            }

            if (paths != null)
            {
                for (int i = 0; i < paths.Length; i++)
                {
                    string p = paths[i];
                    if (Directory.Exists(p) || SupportedExtensions.Contains(Path.GetExtension(p))) return true;
                }
            }
            return false;
        }

        public static List<GameObject> FindAvatarsInActiveScenes()
        {
            var avatars = new List<GameObject>();
            var seenIds = new HashSet<int>();
            for (int s = 0; s < SceneManager.sceneCount; s++)
            {
                Scene scene = SceneManager.GetSceneAt(s);
                if (!scene.isLoaded) continue;
                GameObject[] roots = scene.GetRootGameObjects();
                for (int r = 0; r < roots.Length; r++)
                {
                    Animator[] animators = roots[r].GetComponentsInChildren<Animator>(true);
                    if (animators.Length == 0) continue;
                    GameObject candidate = WalkToAvatarRoot(animators[0].gameObject);
                    if (seenIds.Add(candidate.GetInstanceID()))
                    {
                        avatars.Add(candidate);
                    }
                }
            }
            return avatars;
        }

        // GTA V ped budget of ped_damage_helper.enforce_ped_rpf7_poly_budget (blood decals on, the default).
        public const int GtavPedTriangleBudget = 310000;
        private static int _triCacheId, _triCacheCount;
        private static double _triCacheAt = -10.0;

        /// <summary>Triangles of the enabled mesh renderers under the avatar (refreshed every 2 s).</summary>
        public static int CountActiveTriangles(GameObject root)
        {
            if (root == null) return 0;
            if (root.GetInstanceID() == _triCacheId && EditorApplication.timeSinceStartup - _triCacheAt < 2.0) return _triCacheCount;
            long totalTris = 0;
            foreach (Renderer rend in root.GetComponentsInChildren<Renderer>(false))
            {
                MeshFilter filterComp = rend is MeshRenderer ? rend.GetComponent<MeshFilter>() : null;
                Mesh meshRef = rend is SkinnedMeshRenderer skinned ? skinned.sharedMesh : (filterComp != null ? filterComp.sharedMesh : null);
                if (!rend.enabled || meshRef == null) continue;
                for (int subIdx = 0; subIdx < meshRef.subMeshCount; subIdx++) totalTris += meshRef.GetIndexCount(subIdx) / 3;
            }
            (_triCacheId, _triCacheCount, _triCacheAt) = (root.GetInstanceID(), (int)Math.Min(totalTris, int.MaxValue), EditorApplication.timeSinceStartup);
            return _triCacheCount;
        }

        /// <summary>Show the triangle count and warn when the avatar is over the GTA V ped budget.</summary>
        public static void DrawTriangleBudget(GameObject root, UiLanguageMode langMode)
        {
            int triCount = CountActiveTriangles(root); if (triCount <= 0) return;
            bool overBudget = triCount > GtavPedTriangleBudget, farOver = triCount > GtavPedTriangleBudget * 2;
            string infoText = Vrc2GtavLocalization.Format(langMode, "avatar.tri_count", triCount, GtavPedTriangleBudget);
            if (overBudget) infoText += "\n" + Vrc2GtavLocalization.Get(langMode, farOver ? "avatar.tri_far_over" : "avatar.tri_over");
            EditorGUILayout.HelpBox(infoText, farOver ? MessageType.Error : (overBudget ? MessageType.Warning : MessageType.Info));
        }

        public static GameObject WalkToAvatarRoot(GameObject go)
        {
            if (go == null) return null;
            Transform current = go.transform;
            Transform topAnimator = null;
            while (current != null)
            {
                if (current.GetComponent<Animator>() != null)
                {
                    topAnimator = current;
                }
                current = current.parent;
            }
            if (topAnimator != null) return topAnimator.gameObject;

            Transform topRoot = go.transform;
            while (topRoot.parent != null) topRoot = topRoot.parent;
            return topRoot.gameObject;
        }

        public static string ToAbsoluteProjectPath(string assetRelativePath)
        {
            if (string.IsNullOrWhiteSpace(assetRelativePath)) return string.Empty;
            string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
            return Path.GetFullPath(Path.Combine(projectRoot, assetRelativePath));
        }

        public static string ToAssetRelativePath(string fullPath)
        {
            string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
            string normalizedFull = fullPath.Replace('\\', '/');
            string normalizedRoot = projectRoot.Replace('\\', '/').TrimEnd('/') + "/";
            return normalizedFull.StartsWith(normalizedRoot, StringComparison.OrdinalIgnoreCase)
                ? normalizedFull.Substring(normalizedRoot.Length)
                : string.Empty;
        }

        private static T TryLoadAssetAtDiskPath<T>(string fullPath) where T : UnityEngine.Object
        {
            string rel = ToAssetRelativePath(fullPath);
            return string.IsNullOrEmpty(rel) ? null : AssetDatabase.LoadAssetAtPath<T>(rel);
        }

        public static ResolvedAvatarSource HandleDragAndDrop(Rect dropRect, ResolvedAvatarSource current)
        {
            Event evt = Event.current;
            if (!dropRect.Contains(evt.mousePosition)) return current;
            if (evt.type != EventType.DragUpdated && evt.type != EventType.DragPerform) return current;
            if (!CanAcceptDrag(DragAndDrop.objectReferences, DragAndDrop.paths)) return current;

            DragAndDrop.visualMode = DragAndDropVisualMode.Copy;
            ResolvedAvatarSource updated = current;
            if (evt.type == EventType.DragPerform)
            {
                DragAndDrop.AcceptDrag();
                if (DragAndDrop.objectReferences != null && DragAndDrop.objectReferences.Length > 0)
                    updated = ResolveObject(DragAndDrop.objectReferences[0]);
                else if (DragAndDrop.paths != null && DragAndDrop.paths.Length > 0)
                    updated = ResolveExternalPath(DragAndDrop.paths[0]);
                GUI.changed = true;
            }
            evt.Use();
            return updated;
        }

        public static void ShowSceneAvatarMenu(string emptyLabel, Action<ResolvedAvatarSource> onSelected)
        {
            var menu = new GenericMenu();
            List<GameObject> found = FindAvatarsInActiveScenes();
            if (found.Count == 0) menu.AddDisabledItem(new GUIContent(emptyLabel));
            else
            {
                for (int i = 0; i < found.Count; i++)
                {
                    GameObject go = found[i];
                    menu.AddItem(new GUIContent(go.name + " (" + go.scene.name + ")"), false, () =>
                        onSelected?.Invoke(ResolveObject(go)));
                }
            }
            menu.ShowAsContext();
        }

        /// <summary>Locate VRCAvatarDescriptor on a GameObject without requiring a VRChat SDK compile reference.</summary>
        private static Component FindVrcAvatarDescriptorComponent(GameObject root)
        {
            if (root == null) return null;
            Component[] direct = root.GetComponents<Component>();
            for (int i = 0; i < direct.Length; i++)
            {
                if (IsVrcAvatarDescriptor(direct[i])) return direct[i];
            }
            Component[] nested = root.GetComponentsInChildren<Component>(true);
            for (int i = 0; i < nested.Length; i++)
            {
                if (IsVrcAvatarDescriptor(nested[i])) return nested[i];
            }
            return null;
        }

        private static bool IsVrcAvatarDescriptor(Component comp)
        {
            if (comp == null) return false;
            string typeName = comp.GetType().Name;
            if (string.Equals(typeName, "VRCAvatarDescriptor", StringComparison.Ordinal)) return true;
            using (var so = new SerializedObject(comp))
            {
                return so.FindProperty("baseAnimationLayers") != null;
            }
        }

        public static string ResolveUnityAssetDiskPath(UnityEngine.Object assetObj)
        {
            if (assetObj == null) return string.Empty;
            string relPath = AssetDatabase.GetAssetPath(assetObj);
            if (string.IsNullOrEmpty(relPath)) return string.Empty;
            string absPath = ToAbsoluteProjectPath(relPath);
            return File.Exists(absPath) ? absPath : string.Empty;
        }

        public static void ClearAnimatorLayerOverrides(Vrc2GtavSlotProfile profile)
        {
            if (profile == null) return;
            profile.FxControllerObj = null;
            profile.FxControllerPath = string.Empty;
            profile.GestureControllerObj = null;
            profile.GestureControllerPath = string.Empty;
            profile.ActionControllerObj = null;
            profile.ActionControllerPath = string.Empty;
            profile.BaseControllerObj = null;
            profile.BaseControllerPath = string.Empty;
            profile.AdditiveControllerObj = null;
            profile.AdditiveControllerPath = string.Empty;
            profile.ExpressionsMenuObj = null;
            profile.ExpressionsMenuPath = string.Empty;
            profile.ExpressionParametersObj = null;
            profile.ExpressionParametersPath = string.Empty;
            profile.AnimatorImportStatus = string.Empty;
        }

        /// <summary>Read Playable Layers, Expressions Menu, and Expression Parameters from VRCAvatarDescriptor.</summary>
        public static bool ImportAnimatorLayersFromDescriptor(
            ResolvedAvatarSource avatar,
            Vrc2GtavSlotProfile profile,
            UiLanguageMode langMode,
            out string statusMessage)
        {
            statusMessage = string.Empty;
            if (profile == null) return false;
            GameObject avatarGo = avatar?.ObjectRef as GameObject;
            if (avatarGo == null && avatar != null && avatar.Kind == AvatarSourceKind.PrefabAsset && !string.IsNullOrWhiteSpace(avatar.SourcePath))
            {
                avatarGo = TryLoadAssetAtDiskPath<GameObject>(avatar.SourcePath);
            }
            if (avatarGo == null)
            {
                statusMessage = Vrc2GtavLocalization.Get(langMode, "anim.import_no_avatar");
                profile.AnimatorImportStatus = statusMessage;
                return false;
            }

            Component descComp = FindVrcAvatarDescriptorComponent(avatarGo);
            if (descComp == null)
            {
                statusMessage = Vrc2GtavLocalization.Get(langMode, "anim.import_no_descriptor");
                profile.AnimatorImportStatus = statusMessage;
                return false;
            }

            ClearAnimatorLayerOverrides(profile);
            int importedControllers = 0;
            bool importedMenu = false;
            bool importedParams = false;

            using (var so = new SerializedObject(descComp))
            {
                SerializedProperty customizeProp = so.FindProperty("customizeAnimationLayers");
                SerializedProperty baseLayersProp = so.FindProperty("baseAnimationLayers");
                bool useCustomLayers = customizeProp == null || customizeProp.boolValue;
                if (useCustomLayers && baseLayersProp != null && baseLayersProp.isArray)
                {
                    var foundByType = new Dictionary<int, RuntimeAnimatorController>();
                    for (int i = 0; i < baseLayersProp.arraySize; i++)
                    {
                        SerializedProperty entry = baseLayersProp.GetArrayElementAtIndex(i);
                        SerializedProperty typeProp = entry.FindPropertyRelative("type");
                        SerializedProperty isDefaultProp = entry.FindPropertyRelative("isDefault");
                        SerializedProperty ctrlProp = entry.FindPropertyRelative("animatorController");
                        if (typeProp == null || ctrlProp == null) continue;
                        int layerType = typeProp.intValue;
                        bool isDefault = isDefaultProp != null && isDefaultProp.boolValue;
                        var ctrlObj = !isDefault ? ctrlProp.objectReferenceValue as RuntimeAnimatorController : null;
                        foundByType[layerType] = ctrlObj;
                    }
                    if (foundByType.TryGetValue(5, out RuntimeAnimatorController fxCtrl) && fxCtrl != null)
                    {
                        profile.FxControllerObj = fxCtrl;
                        profile.FxControllerPath = ResolveUnityAssetDiskPath(fxCtrl);
                        importedControllers++;
                    }
                    if (foundByType.TryGetValue(3, out RuntimeAnimatorController gestCtrl) && gestCtrl != null)
                    {
                        profile.GestureControllerObj = gestCtrl;
                        profile.GestureControllerPath = ResolveUnityAssetDiskPath(gestCtrl);
                        importedControllers++;
                    }
                    if (foundByType.TryGetValue(4, out RuntimeAnimatorController actCtrl) && actCtrl != null)
                    {
                        profile.ActionControllerObj = actCtrl;
                        profile.ActionControllerPath = ResolveUnityAssetDiskPath(actCtrl);
                        importedControllers++;
                    }
                    if (foundByType.TryGetValue(0, out RuntimeAnimatorController baseCtrl) && baseCtrl != null)
                    {
                        profile.BaseControllerObj = baseCtrl;
                        profile.BaseControllerPath = ResolveUnityAssetDiskPath(baseCtrl);
                        importedControllers++;
                    }
                    if (foundByType.TryGetValue(2, out RuntimeAnimatorController addCtrl) && addCtrl != null)
                    {
                        profile.AdditiveControllerObj = addCtrl;
                        profile.AdditiveControllerPath = ResolveUnityAssetDiskPath(addCtrl);
                        importedControllers++;
                    }
                }

                SerializedProperty customExprProp = so.FindProperty("customExpressions");
                bool useCustomExpr = customExprProp == null || customExprProp.boolValue;
                if (useCustomExpr)
                {
                    SerializedProperty menuProp = so.FindProperty("expressionsMenu");
                    if (menuProp != null && menuProp.objectReferenceValue != null)
                    {
                        profile.ExpressionsMenuObj = menuProp.objectReferenceValue;
                        profile.ExpressionsMenuPath = ResolveUnityAssetDiskPath(menuProp.objectReferenceValue);
                        importedMenu = true;
                    }
                    SerializedProperty paramsProp = so.FindProperty("expressionParameters");
                    if (paramsProp != null && paramsProp.objectReferenceValue != null)
                    {
                        profile.ExpressionParametersObj = paramsProp.objectReferenceValue;
                        profile.ExpressionParametersPath = ResolveUnityAssetDiskPath(paramsProp.objectReferenceValue);
                        importedParams = true;
                    }
                }
            }

            statusMessage = Vrc2GtavLocalization.Format(
                langMode,
                "anim.import_done",
                importedControllers,
                importedMenu ? "OK" : "-",
                importedParams ? "OK" : "-");
            profile.AnimatorImportStatus = statusMessage;
            return true;
        }
    }

    // VRChat deprecated the Dynamic Bone asset and only PhysBones are ported, so an avatar using it is not built.
    // Scene and prefab objects are checked here; the Python builder checks the files (.zip, .unitypackage, .unity).
    internal static class U2RDynamicBoneGuard
    {
        public static string Describe(UiLanguageMode langMode, ResolvedAvatarSource avatar)
        {
            if (!(avatar?.ObjectRef is GameObject root)) return null;
            var found = new List<string>();
            MonoBehaviour[] components = root.GetComponentsInChildren<MonoBehaviour>(true);
            for (int i = 0; i < components.Length; i++)
            {
                MonoBehaviour comp = components[i];
                if (comp == null || comp.GetType().Name != "DynamicBone" || IsEditorOnly(comp.transform, root.transform)) continue;
                if (!found.Contains(comp.name)) found.Add(comp.name);
            }
            if (found.Count == 0) return null;
            string listed = string.Join(", ", found.GetRange(0, Math.Min(6, found.Count)));
            if (found.Count > 6) listed += " (+" + (found.Count - 6) + ")";
            return Vrc2GtavLocalization.Format(langMode, "avatar.dynamic_bone", avatar.AvatarName, listed);
        }

        public static string DescribeFirstBlocked(
            UiLanguageMode langMode, Vrc2GtavExportOptions opts, ResolvedAvatarSource single, IList<ProtagonistAvatarSlot> slots)
        {
            if (!opts.PerProtagonistSlots) return Describe(langMode, single);
            List<ProtagonistAvatarSlot> enabled = Vrc2GtavMultiSlotUi.GetEnabledSlots(slots, opts);
            for (int i = 0; i < enabled.Count; i++)
            {
                string message = Describe(langMode, enabled[i].Avatar);
                if (message != null) return message;
            }
            return null;
        }

        private static bool IsEditorOnly(Transform node, Transform root)
        {
            for (Transform step = node; step != null; step = step.parent)
            {
                if (step.CompareTag("EditorOnly")) return true;
                if (step == root) break;
            }
            return false;
        }
    }

    [Serializable]
    internal sealed class ProtagonistAvatarSlot
    {
        public string PedModel;
        public string LabelKey;
        public string ShortLabelKey;
        public ResolvedAvatarSource Avatar = new ResolvedAvatarSource();
        public readonly Vrc2GtavSlotProfile Profile = new Vrc2GtavSlotProfile();
        public readonly Vrc2GtavTexturesPanel Textures = new Vrc2GtavTexturesPanel();
    }

    internal static class Vrc2GtavMultiSlotUi
    {
        public static List<ProtagonistAvatarSlot> CreateDefaultSlots()
        {
            var slots = new List<ProtagonistAvatarSlot>
            {
                new ProtagonistAvatarSlot { PedModel = "player_zero", LabelKey = "target.michael", ShortLabelKey = "target.short_michael" },
                new ProtagonistAvatarSlot { PedModel = "player_one", LabelKey = "target.franklin", ShortLabelKey = "target.short_franklin" },
                new ProtagonistAvatarSlot { PedModel = "player_two", LabelKey = "target.trevor", ShortLabelKey = "target.short_trevor" }
            };
            Vrc2GtavStoryNpcs.AddSlots(slots);
            return slots;
        }

        public static bool IsSlotEnabled(Vrc2GtavExportOptions opts, string pedModel)
        {
            if (opts == null) return false;
            if (pedModel == "player_zero") return opts.TargetMichael;
            if (pedModel == "player_one") return opts.TargetFranklin;
            if (pedModel == "player_two") return opts.TargetTrevor;
            return opts.StoryNpcs.Contains(pedModel);
        }

        public static List<ProtagonistAvatarSlot> GetEnabledSlots(
            IList<ProtagonistAvatarSlot> slots, Vrc2GtavExportOptions opts)
        {
            var enabled = new List<ProtagonistAvatarSlot>(3);
            if (slots == null) return enabled;
            for (int i = 0; i < slots.Count; i++)
            {
                ProtagonistAvatarSlot slot = slots[i];
                if (slot != null && IsSlotEnabled(opts, slot.PedModel)) enabled.Add(slot);
            }
            return enabled;
        }

        public static bool AreAllEnabledSlotsValid(
            IList<ProtagonistAvatarSlot> slots, Vrc2GtavExportOptions opts)
        {
            List<ProtagonistAvatarSlot> enabled = GetEnabledSlots(slots, opts);
            if (enabled.Count == 0) return false;
            for (int i = 0; i < enabled.Count; i++)
            {
                if (!enabled[i].Avatar.IsValid) return false;
            }
            return true;
        }


        public static void SaveAllDirtyAvatarScenes(
            ResolvedAvatarSource mainAvatar,
            IList<ProtagonistAvatarSlot> slots,
            bool autoSaveScene)
        {
            if (!autoSaveScene) return;
            var savedScenes = new HashSet<Scene>();
            TrySaveAvatarScene(mainAvatar, savedScenes);
            if (slots != null)
            {
                for (int i = 0; i < slots.Count; i++) TrySaveAvatarScene(slots[i]?.Avatar, savedScenes);
            }
        }

        private static void TrySaveAvatarScene(ResolvedAvatarSource avatar, HashSet<Scene> savedScenes)
        {
            if (avatar == null || avatar.Kind != AvatarSourceKind.SceneGameObject) return;
            if (!(avatar.ObjectRef is GameObject go) || !go.scene.IsValid() || !go.scene.isDirty) return;
            if (savedScenes.Add(go.scene)) EditorSceneManager.SaveScene(go.scene);
            avatar.IsSceneDirty = go.scene.isDirty;
        }

        public static ProtagonistAvatarSlot DrawSlotTabStrip(
            UiLanguageMode langMode,
            Vrc2GtavExportOptions opts,
            IList<ProtagonistAvatarSlot> slots,
            ref string activePedModel,
            Action onStateChanged)
        {
            List<ProtagonistAvatarSlot> enabled = GetEnabledSlots(slots, opts);
            if (enabled.Count == 0) return null;

            int activeIdx = 0;
            for (int i = 0; i < enabled.Count; i++)
            {
                if (string.Equals(enabled[i].PedModel, activePedModel, StringComparison.Ordinal))
                {
                    activeIdx = i;
                    break;
                }
            }

            string emptyTxt = Vrc2GtavLocalization.Get(langMode, "slot.tab_empty");
            var labels = new string[enabled.Count];
            for (int i = 0; i < enabled.Count; i++)
            {
                ProtagonistAvatarSlot sl = enabled[i];
                string shortPed = Vrc2GtavLocalization.Get(langMode, sl.ShortLabelKey);
                string avTitle = sl.Avatar.IsValid
                    ? (!string.IsNullOrWhiteSpace(sl.Profile.AvatarNameOverride) ? sl.Profile.AvatarNameOverride.Trim() : sl.Avatar.AvatarName)
                    : emptyTxt;
                if (avTitle.Length > 18) avTitle = avTitle.Substring(0, 16) + "..";
                labels[i] = (sl.Avatar.IsValid ? "[OK] " : "[!] ") + shortPed + ": " + avTitle;
            }

            // rows of three: story characters can add many tabs
            int columns = Mathf.Min(3, enabled.Count);
            int rows = (enabled.Count + columns - 1) / columns;
            int nextIdx = GUILayout.SelectionGrid(activeIdx, labels, columns, GUILayout.Height(26f * rows));
            ProtagonistAvatarSlot activeSlot = enabled[Mathf.Clamp(nextIdx, 0, enabled.Count - 1)];
            activePedModel = activeSlot.PedModel;

            EditorGUILayout.BeginHorizontal();
            EditorGUILayout.LabelField(
                Vrc2GtavLocalization.Format(langMode, "slot.editing", Vrc2GtavLocalization.Get(langMode, activeSlot.LabelKey)),
                EditorStyles.miniBoldLabel);
            bool hasCopySource = HasOtherConfiguredSlot(enabled, activeSlot);
            using (new EditorGUI.DisabledScope(!hasCopySource))
            {
                if (GUILayout.Button(Vrc2GtavLocalization.Get(langMode, "slot.copy_from"), EditorStyles.miniButton, GUILayout.Width(108f)))
                {
                    ShowCopySlotMenu(langMode, enabled, activeSlot, onStateChanged);
                }
            }
            EditorGUILayout.EndHorizontal();

            var missing = new List<string>();
            for (int i = 0; i < enabled.Count; i++)
            {
                if (!enabled[i].Avatar.IsValid) missing.Add(Vrc2GtavLocalization.Get(langMode, enabled[i].ShortLabelKey));
            }
            if (missing.Count > 0)
            {
                EditorGUILayout.HelpBox(
                    Vrc2GtavLocalization.Format(langMode, "slot.missing_list", string.Join(", ", missing)),
                    MessageType.Warning);
            }
            return activeSlot;
        }

        private static bool HasOtherConfiguredSlot(IList<ProtagonistAvatarSlot> enabled, ProtagonistAvatarSlot current)
        {
            for (int i = 0; i < enabled.Count; i++)
            {
                if (enabled[i] != current && enabled[i].Avatar.IsValid) return true;
            }
            return false;
        }

        private static void ShowCopySlotMenu(
            UiLanguageMode langMode,
            IList<ProtagonistAvatarSlot> enabled,
            ProtagonistAvatarSlot target,
            Action onStateChanged)
        {
            var menu = new GenericMenu();
            for (int i = 0; i < enabled.Count; i++)
            {
                ProtagonistAvatarSlot src = enabled[i];
                if (src == target || !src.Avatar.IsValid) continue;
                string shortPed = Vrc2GtavLocalization.Get(langMode, src.ShortLabelKey);
                ProtagonistAvatarSlot captured = src;
                menu.AddItem(
                    new GUIContent(Vrc2GtavLocalization.Format(langMode, "slot.copy_all_item", shortPed)),
                    false,
                    () =>
                    {
                        target.Avatar = Vrc2GtavMultiSlotSync.CloneSource(captured.Avatar);
                        target.Profile.CopyFrom(captured.Profile);
                        target.Textures.SyncWithAvatar(target.Avatar);
                        target.Textures.CopyOverridesFrom(captured.Textures);
                        onStateChanged?.Invoke();
                    });
                menu.AddItem(
                    new GUIContent(Vrc2GtavLocalization.Format(langMode, "slot.copy_opts_item", shortPed)),
                    false,
                    () =>
                    {
                        target.Profile.CopyFrom(captured.Profile);
                        target.Textures.CopyOverridesFrom(captured.Textures);
                        onStateChanged?.Invoke();
                    });
            }
            menu.ShowAsContext();
        }
    }
}
