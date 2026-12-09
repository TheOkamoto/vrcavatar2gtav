using System;
using System.Collections.Generic;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    /// <summary>
    /// NDMF and Modular Avatar must be installed in the project, in the Packages folder or in the Assets folder (either
    /// one works): without them the bake and the Modular Avatar plan cannot run. An avatar that comes from a compressed
    /// file is the shipped one, with no Modular Avatar or NDMF step, so nothing is required for it.
    /// </summary>
    internal static class U2RNdmfDependencyGuard
    {
        private static readonly string[,] Required =
        {
            { "NDMF", "nadena.dev.ndmf.AvatarProcessor" },
            { "Modular Avatar", "nadena.dev.modular_avatar.core.ModularAvatarMergeAnimator" }
        };

        /// <summary>Display names of the packages that are not installed (empty when both are).</summary>
        public static List<string> Missing()
        {
            var missing = new List<string>();
            for (int i = 0; i < Required.GetLength(0); i++)
            {
                if (!IsLoaded(Required[i, 1])) missing.Add(Required[i, 0]);
            }
            return missing;
        }

        /// <summary>Where a package lives: "Packages" or "Assets" (a type loaded from loose scripts), "" when absent.</summary>
        public static string Where(string typeName)
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (asm.GetType(typeName, false) == null) continue;
                return UnityEditor.PackageManager.PackageInfo.FindForAssembly(asm) != null ? "Packages" : "Assets";
            }
            return string.Empty;
        }

        private static bool IsLoaded(string typeName)
        {
            return Where(typeName).Length > 0;
        }

        /// <summary>Error text for a scene or prefab avatar when a package is missing; null otherwise.</summary>
        public static string Describe(UiLanguageMode langMode, ResolvedAvatarSource avatar)
        {
            if (avatar == null || !avatar.IsValid || avatar.Kind == AvatarSourceKind.ArchiveOrFile) return null;
            List<string> missing = Missing();
            if (missing.Count == 0) return null;
            return Vrc2GtavLocalization.Format(langMode, "avatar.ndmf_missing", string.Join(", ", missing));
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
    }
}
