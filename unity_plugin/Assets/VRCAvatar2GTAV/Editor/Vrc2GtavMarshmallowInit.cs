// Marshmallow PB (wataameya) is a Modular Avatar / NDMF plugin whose component only works after its inspector initialised it: the version
// ("2.0"), the lists of avatar and PhysBone presets and the breast bones come from opening the inspector once. An avatar nobody opened for a
// long time keeps the empty component and the NDMF build stops with "An internal error has occurred" (marshmallow_PB_MA, `_Error_NotInitialized`).
// The exporter does what the inspector does, so nobody has to remember to open the component first. The asset is reached by reflection: without
// it nothing happens.
// Only what is missing is filled: a component that is already initialised is left exactly as it is.
// - The throw-away copy the export bakes (`PrepareClone`): initialised, and a component saved by the old 1.x asset (it carries a `_lang_number`
//   other than 100) is migrated with the same reset the "Re-initialize" button of the inspector does (it keeps the language, preset, breast
//   blendshape, breast bones and scale, and sets everything else back to the defaults).
// - The avatar of the user (`PrepareSource`, `markDirty`): it only receives what is missing, with an Undo step, a prefab override record when
//   the component belongs to a prefab instance, and the scene marked as changed, so that saving it keeps the set-up and the NDMF Console stops
//   showing the error. It is never reset behind the user's back: a 1.x component there is only reported.
using System;
using System.Reflection;
using UnityEditor;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    internal static class Vrc2GtavMarshmallowInit
    {
        private const string ComponentTypeName = "wataameya.marshmallow_PB.ndmf.marshmallow_PB_MA";
        private const string EditorTypeName = "wataameya.marshmallow_PB.ndmf.editor.marshmallow_PB_MA_Editor";
        private const string CurrentVersion = "2.0";
        private const BindingFlags AnyMember = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;

        /// <summary>The avatar of the user (not the copy): fills what is missing with an Undo step and marks the scene as changed, so that saving it
        /// keeps the set-up and the NDMF Console stops showing the error. A prefab asset has no scene to mark and is skipped.</summary>
        public static void PrepareSource(GameObject source)
        {
            if (source == null || !source.scene.IsValid()) return;
            EnsureInitialized(source, out string note, true);
            if (!string.IsNullOrEmpty(note)) Debug.LogWarning("[Vrc2Gtav] " + note);
        }

        /// <summary>The throw-away copy the export bakes: initialised, and a component of the old asset migrated like the inspector's Re-initialize.</summary>
        public static void PrepareClone(GameObject clone)
        {
            int done = EnsureInitialized(clone, out string note, false, true);
            if (done > 0) Debug.Log("[Vrc2Gtav] Marshmallow PB initialised on the copy (" + done + " component(s)).");
            if (!string.IsNullOrEmpty(note)) Debug.LogWarning("[Vrc2Gtav] " + note);
        }

        /// <summary>Initialises every Marshmallow PB component under `avatarRoot`; returns how many were changed. `message` says what is still missing.</summary>
        public static int EnsureInitialized(GameObject avatarRoot, out string message, bool markDirty = false, bool migrateOldVersion = false)
        {
            message = string.Empty;
            Type componentType = FindType(ComponentTypeName);
            if (avatarRoot == null || componentType == null) return 0;
            Type editorType = FindType(EditorTypeName);
            int changed = 0;
            foreach (Component component in avatarRoot.GetComponentsInChildren(componentType, true))
            {
                string versionBefore = componentType.GetField("_version")?.GetValue(component) as string;
                try
                {
                    if (markDirty) Undo.RecordObject(component, "VRC2GTAV: initialise Marshmallow PB");
                    bool didChange = InitializeOne(avatarRoot, component, componentType, editorType, migrateOldVersion, out string missing);
                    if (didChange)
                    {
                        changed++;
                        if (markDirty) MarkChanged(component);
                    }
                    if (!string.IsNullOrEmpty(missing)) message += (message.Length > 0 ? "; " : string.Empty) + missing;
                }
                catch (Exception error)
                {
                    // a step by reflection failed half way: the component must not stay stamped with the new version and no preset (it would never be initialised again);
                    // what was filled is still recorded for the avatar of the user, and the message is the one of the asset, not the generic TargetInvocationException
                    componentType.GetField("_version")?.SetValue(component, versionBefore);
                    if (markDirty) MarkChanged(component);
                    message += (message.Length > 0 ? "; " : string.Empty) + "Marshmallow PB: " + (error.InnerException ?? error).Message;
                }
            }
            return changed;
        }

        private static void MarkChanged(Component component)
        {
            EditorUtility.SetDirty(component);
            if (PrefabUtility.IsPartOfPrefabInstance(component)) PrefabUtility.RecordPrefabInstancePropertyModifications(component);  // without it the override is not saved with the scene
            if (component.gameObject.scene.IsValid()) UnityEditor.SceneManagement.EditorSceneManager.MarkSceneDirty(component.gameObject.scene);
        }

        private static bool InitializeOne(GameObject avatarRoot, Component component, Type componentType, Type editorType, bool migrateOldVersion, out string missing)
        {
            missing = string.Empty;
            bool changed = false, stampedFresh = false, avatarSet = false;
            FieldInfo version = componentType.GetField("_version");
            FieldInfo avatarField = componentType.GetField("_avatar");
            FieldInfo presetsField = componentType.GetField("_presets");
            FieldInfo indexField = componentType.GetField("_index");
            if (version == null || avatarField == null || presetsField == null || indexField == null) return false;
            string savedVersion = version.GetValue(component) as string;
            if (!string.Equals(savedVersion, CurrentVersion, StringComparison.Ordinal))
            {
                // a new component carries "0.0" and `_lang_number` 100; anything else was saved by the old asset and is the inspector's to migrate
                bool freshComponent = (string.IsNullOrEmpty(savedVersion) || savedVersion == "0.0") && (int)(componentType.GetField("_lang_number")?.GetValue(component) ?? 100) == 100;
                if (!freshComponent)
                {
                    if (!migrateOldVersion) { missing = "Marshmallow PB: this component was saved by an older version of the asset; open it in the inspector and press Re-initialize to update it"; return false; }
                    ResetLikeTheInspector(component, componentType);
                }
                version.SetValue(component, CurrentVersion);
                changed = true;
                stampedFresh = freshComponent;
            }
            if (avatarField.GetValue(component) as GameObject == null) { avatarField.SetValue(component, avatarRoot); changed = true; avatarSet = true; }
            if (PresetAt(presetsField, indexField, component) == null && editorType != null)
            {
                // the inspector fills the lists in its own two methods; they only need the component
                UnityEditor.Editor editor = UnityEditor.Editor.CreateEditor(component, editorType);
                try
                {
                    editorType.GetField("marshmallow", AnyMember)?.SetValue(editor, component);
                    editorType.GetMethod("InitializeAvatarPreset", AnyMember)?.Invoke(editor, null);
                    editorType.GetMethod("InitializePhysbonePreset", AnyMember)?.Invoke(editor, null);
                }
                finally
                {
                    UnityEngine.Object.DestroyImmediate(editor);
                }
                if (PresetAt(presetsField, indexField, component) != null) changed = true;  // the lists were filled; otherwise the message below says the preset is missing
            }
            UnityEngine.Object preset = PresetAt(presetsField, indexField, component);
            if (preset == null)
            {
                missing = "Marshmallow PB: no avatar preset " + indexField.GetValue(component) + " in the asset";
                // a component stamped "2.0" with no preset would never be initialised again: a fresh one goes back to what it was (the next export tries again) and that is no change (audit of 29/12/2026, agy)
                if (stampedFresh) { version.SetValue(component, savedVersion); changed = avatarSet; }
                return changed;
            }
            if ((int)indexField.GetValue(component) != 0) changed |= FillBonesFromPreset(avatarRoot, component, componentType, preset);
            foreach (string boneField in new[] { "_Breast_L", "_Breast_R" })
            {
                if (componentType.GetField(boneField)?.GetValue(component) as GameObject == null)
                    missing += (missing.Length > 0 ? ", " : "Marshmallow PB: set ") + boneField;
            }
            return changed;
        }

        // "Re-initialize" of the inspector (marshmallow_PB_MA_Editor, `_reinitializing`): reset the component, keep six settings, stamp the version
        private static void ResetLikeTheInspector(Component component, Type componentType)
        {
            string[] kept = { "_lang", "_index", "_breast_blendshape", "_Breast_L", "_Breast_R", "_breast_scale" };
            object[] values = new object[kept.Length];
            for (int slot = 0; slot < kept.Length; slot++) values[slot] = componentType.GetField(kept[slot])?.GetValue(component);
            Unsupported.SmartReset(component);
            for (int slot = 0; slot < kept.Length; slot++) componentType.GetField(kept[slot])?.SetValue(component, values[slot]);
        }

        private static UnityEngine.Object PresetAt(FieldInfo presetsField, FieldInfo indexField, Component component)
        {
            Array presets = presetsField.GetValue(component) as Array;
            int index = (int)indexField.GetValue(component);
            return presets != null && index >= 0 && index < presets.Length ? presets.GetValue(index) as UnityEngine.Object : null;
        }

        // The same lookups the inspector makes when the avatar preset is chosen: the breast bones and the colliders by their path under the avatar
        private static bool FillBonesFromPreset(GameObject avatarRoot, Component component, Type componentType, UnityEngine.Object preset)
        {
            bool changed = false;
            Type presetType = preset.GetType();
            foreach (var pair in new[] { new[] { "_Breast_L", "path_breast_L" }, new[] { "_Breast_R", "path_breast_R" } })
            {
                FieldInfo boneField = componentType.GetField(pair[0]);
                string path = presetType.GetField(pair[1])?.GetValue(preset) as string;
                if (boneField == null || string.IsNullOrEmpty(path) || boneField.GetValue(component) as GameObject != null) continue;
                Transform bone = avatarRoot.transform.Find(path);
                if (bone != null && bone != avatarRoot.transform) { boneField.SetValue(component, bone.gameObject); changed = true; }
            }
            Array colliders = componentType.GetField("_PhysBone_collider")?.GetValue(component) as Array;
            string[] paths = presetType.GetField("path_collider")?.GetValue(preset) as string[];
            if (colliders == null || paths == null) return changed;
            for (int slot = 0; slot < colliders.Length && slot < paths.Length; slot++)
            {
                if (string.IsNullOrEmpty(paths[slot]) || (colliders.GetValue(slot) as UnityEngine.Object) != null) continue; // a collider already chosen stays (a destroyed or lost one is "fake null" for Unity: compared as UnityEngine.Object)
                Transform holder = avatarRoot.transform.Find(paths[slot]);
                Component collider = holder != null && holder != avatarRoot.transform ? holder.GetComponent(colliders.GetType().GetElementType()) : null;
                if (collider != null) { colliders.SetValue(collider, slot); changed = true; }
            }
            return changed;
        }

        private static Type FindType(string fullName)
        {
            foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type found = assembly.GetType(fullName, false);
                if (found != null) return found;
            }
            return null;
        }
    }
}
