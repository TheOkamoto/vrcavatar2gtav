using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    [Serializable]
    internal sealed class Vrc2GtavExportOptions
    {
        public bool TargetMichael = true;
        public bool TargetFranklin;
        public bool TargetTrevor;
        public bool PerProtagonistSlots;
        public readonly HashSet<string> StoryNpcs = new HashSet<string>();  // keys of Vrc2GtavStoryNpcs
        public bool UserDisabledPerSlotForMulti;
        public bool UserEnabledPerSlotForSingle;
        public bool DeployToMods = true;
        public bool NoBackup;  // --no-backup: the deploy overwrites the game archives without copying them to backups/ first
        public string LastSingleTargetPed = "player_zero";
        public readonly Vrc2GtavSlotProfile Shared = new Vrc2GtavSlotProfile();
    }

    internal static class Vrc2GtavCommandBuilder
    {
        public static readonly string[] SourceModes = { "auto", "unity", "cfg" };
        public static readonly int[] AtlasResolutions = { 512, 1024, 2048, 4096, 8192 };
        public static readonly int[] NormalResolutions = { 0, 64, 256, 512, 1024 };
        public static readonly int[] SecondaryResolutions = { 0, 512, 1024, 2048 };

        public static int GetAtlasResolution(Vrc2GtavSlotProfile prof)
        {
            int idx = prof != null ? prof.AtlasResolutionIdx : 2;
            return AtlasResolutions[Mathf.Clamp(idx, 0, AtlasResolutions.Length - 1)];
        }

        public static int GetNormalResolution(Vrc2GtavSlotProfile prof)
        {
            int idx = prof != null ? prof.NormalResolutionIdx : 0;
            return NormalResolutions[Mathf.Clamp(idx, 0, NormalResolutions.Length - 1)];
        }

        public static int GetSecondaryResolution(Vrc2GtavSlotProfile prof)
        {
            int idx = prof != null ? prof.SecondaryResolutionIdx : 0;
            return SecondaryResolutions[Mathf.Clamp(idx, 0, SecondaryResolutions.Length - 1)];
        }

        public static string BuildTargetPedCsv(Vrc2GtavExportOptions opts)
        {
            var slots = new List<string>(3);
            if (opts.TargetMichael) slots.Add("player_zero");
            if (opts.TargetFranklin) slots.Add("player_one");
            if (opts.TargetTrevor) slots.Add("player_two");
            foreach (string key in opts.StoryNpcs) slots.AddRange(Vrc2GtavStoryNpcs.ModelsFor(key));
            return string.Join(",", slots);
        }

        public static bool HasAnyTarget(Vrc2GtavExportOptions opts)
        {
            return opts.TargetMichael || opts.TargetFranklin || opts.TargetTrevor || opts.StoryNpcs.Count > 0;
        }
        public static int CountSelectedTargets(Vrc2GtavExportOptions opts)
        {
            if (opts == null) return 0;
            return (opts.TargetMichael ? 1 : 0) + (opts.TargetFranklin ? 1 : 0) + (opts.TargetTrevor ? 1 : 0) + opts.StoryNpcs.Count;
        }

        private static string EscapeJson(string value)
        {
            if (string.IsNullOrEmpty(value)) return string.Empty;
            return value.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", "").Replace("\n", "");
        }

        private static string NormalizeBackendPath(string value, bool useWsl)
        {
            if (string.IsNullOrWhiteSpace(value)) return string.Empty;
            return useWsl
                ? Vrc2GtavIniAndWsl.ToWslPathIfWindows(value)
                : Vrc2GtavIniAndWsl.SanitizePathForWindows(value);
        }

        private static void AppendProfileExportFlags(
            List<string> args, Vrc2GtavToolPaths paths, Vrc2GtavSlotProfile prof,
            bool deployToMods, UiLanguageMode langMode, IReadOnlyDictionary<string, string> textureOverrides)
        {
            args.Add("--lang"); args.Add(Vrc2GtavLocalization.ToCliLanguageArg(langMode));
            args.Add(prof.ImportFaceBlendshapes ? "--import-face-blendshapes" : "--no-import-face-blendshapes");
            args.Add(prof.ImportBodyBlendshapes ? "--import-body-blendshapes" : "--no-import-body-blendshapes");
            args.Add(prof.EyeBlink ? "--eye-blink" : "--no-eye-blink");
            if (prof.EyeBlink && prof.ForceBlink) args.Add("--force-blink");
            args.Add(prof.BloodDecals ? "--blood-decals" : "--no-blood-decals");
            args.Add(prof.PhysBoneColliders ? "--physbone-colliders" : "--no-physbone-colliders");
            if (prof.OutlineHull) { args.Add("--outline-hull"); args.Add("1"); }
            args.Add("--blendshapes-source"); args.Add(SourceModes[Mathf.Clamp(prof.BlendshapesSourceIdx, 0, SourceModes.Length - 1)]);
            args.Add("--physbones-source"); args.Add(SourceModes[Mathf.Clamp(prof.PhysbonesSourceIdx, 0, SourceModes.Length - 1)]);
            args.Add("--atlas-size"); args.Add(GetAtlasResolution(prof).ToString(CultureInfo.InvariantCulture));
            int normPx = GetNormalResolution(prof);
            if (normPx > 0) { args.Add("--normal-size"); args.Add(normPx.ToString(CultureInfo.InvariantCulture)); }
            int secPx = GetSecondaryResolution(prof);
            if (secPx > 0) { args.Add("--secondary-atlas-size"); args.Add(secPx.ToString(CultureInfo.InvariantCulture)); }
            if (textureOverrides != null && textureOverrides.Count > 0)
            {
                bool useWsl = Vrc2GtavConfigDiscovery.DetermineShouldUseWsl(paths, paths.BackendMode);
                foreach (var pair in textureOverrides)
                {
                    if (string.IsNullOrWhiteSpace(pair.Key) || string.IsNullOrWhiteSpace(pair.Value)) continue;
                    string texArg = NormalizeBackendPath(pair.Value, useWsl);
                    args.Add("--texture-override");
                    args.Add(pair.Key + "=" + (string.IsNullOrEmpty(texArg) ? pair.Value : texArg));
                }
            }
            if (!deployToMods) args.Add("--no-deploy");
            if (prof.EyeBlink && prof.EyeBlinkStrength > 0.01f) { args.Add("--eye-blink-strength"); args.Add(prof.EyeBlinkStrength.ToString("0.00", CultureInfo.InvariantCulture)); }
            args.Add("--mouth-open-strength");
            args.Add(Mathf.Clamp01(prof.MouthOpenStrength).ToString("0.00", CultureInfo.InvariantCulture));
            if (prof.IdleMouthChosen) args.Add(prof.DisableIdleMouthOpen ? "--disable-idle-mouth-open" : "--no-disable-idle-mouth-open");
            if (prof.PhysbonesMarshmallowOff) args.Add("--no-physbones-marshmallow"); else if (prof.PhysbonesMarshmallow) args.Add("--physbones-marshmallow");
            if (prof.ForceReextract) args.Add("--force-reextract");
            if (!string.IsNullOrWhiteSpace(prof.BlendshapesCfg)) { args.Add("--blendshapes-cfg"); args.Add(prof.BlendshapesCfg); }
            if (!string.IsNullOrWhiteSpace(prof.PhysbonesCfg)) { args.Add("--physbones-cfg"); args.Add(prof.PhysbonesCfg); }
            AppendAnimatorLayerFlags(args, paths, prof);
        }

        private static void AppendAnimatorLayerFlags(
            List<string> args,
            Vrc2GtavToolPaths paths,
            Vrc2GtavSlotProfile prof)
        {
            if (prof == null) return;
            args.Add(prof.ExportAnimatorLayers ? "--animator-export" : "--no-animator-export");
            if (!prof.ExportAnimatorLayers) return;
            args.Add(prof.EnableFxLayer ? "--animator-enable-fx" : "--no-animator-enable-fx");
            args.Add(prof.EnableGestureLayer ? "--animator-enable-gesture" : "--no-animator-enable-gesture");
            args.Add(prof.EnableActionLayer ? "--animator-enable-action" : "--no-animator-enable-action");
            args.Add(prof.EnableBaseLayer ? "--animator-enable-base" : "--no-animator-enable-base");
            args.Add(prof.EnableAdditiveLayer ? "--animator-enable-additive" : "--no-animator-enable-additive");

            bool useWsl = Vrc2GtavConfigDiscovery.DetermineShouldUseWsl(paths, paths.BackendMode);
            AddOptionalPathFlag(args, "--animator-fx-controller", ResolveAnimatorPath(prof.FxControllerObj, prof.FxControllerPath), useWsl);
            AddOptionalPathFlag(args, "--animator-gesture-controller", ResolveAnimatorPath(prof.GestureControllerObj, prof.GestureControllerPath), useWsl);
            AddOptionalPathFlag(args, "--animator-action-controller", ResolveAnimatorPath(prof.ActionControllerObj, prof.ActionControllerPath), useWsl);
            AddOptionalPathFlag(args, "--animator-base-controller", ResolveAnimatorPath(prof.BaseControllerObj, prof.BaseControllerPath), useWsl);
            AddOptionalPathFlag(args, "--animator-additive-controller", ResolveAnimatorPath(prof.AdditiveControllerObj, prof.AdditiveControllerPath), useWsl);
            AddOptionalPathFlag(args, "--animator-menu-asset", ResolveAnimatorPath(prof.ExpressionsMenuObj, prof.ExpressionsMenuPath), useWsl);
            AddOptionalPathFlag(args, "--animator-params-asset", ResolveAnimatorPath(prof.ExpressionParametersObj, prof.ExpressionParametersPath), useWsl);
        }

        private static string ResolveAnimatorPath(UnityEngine.Object assetObj, string fallbackPath)
        {
            string fromObj = Vrc2GtavAvatarResolver.ResolveUnityAssetDiskPath(assetObj);
            if (!string.IsNullOrEmpty(fromObj)) return fromObj;
            return fallbackPath ?? string.Empty;
        }

        private static void AddOptionalPathFlag(List<string> args, string flagName, string rawPath, bool useWsl)
        {
            if (string.IsNullOrWhiteSpace(rawPath)) return;
            string norm = NormalizeBackendPath(rawPath, useWsl);
            args.Add(flagName);
            args.Add(string.IsNullOrEmpty(norm) ? rawPath : norm);
        }

        public static ExecutionCommandSpec BuildExportCommand(
            Vrc2GtavToolPaths paths,
            ResolvedAvatarSource avatar,
            Vrc2GtavExportOptions opts,
            UiLanguageMode langMode,
            IReadOnlyDictionary<string, string> textureOverrides = null,
            bool runBake = false)
        {
            Vrc2GtavSlotProfile prof = opts.Shared;
            var args = new List<string>
            {
                "--source", avatar.SourcePath ?? string.Empty,
                "--target-ped", BuildTargetPedCsv(opts)
            };
            AppendProfileExportFlags(args, paths, prof, opts.DeployToMods, langMode, textureOverrides);
            if (opts.NoBackup) args.Add("--no-backup");
            bool singleWsl = Vrc2GtavConfigDiscovery.DetermineShouldUseWsl(paths, paths.BackendMode);
            AddOptionalPathFlag(args, "--animator-ndmf-bake", Vrc2GtavNdmfBake.BakeForExport(avatar, prof, false, runBake), singleWsl);

            string chosenName = !string.IsNullOrWhiteSpace(prof.AvatarNameOverride)
                ? prof.AvatarNameOverride.Trim()
                : avatar.AvatarName;
            if (!string.IsNullOrWhiteSpace(chosenName))
            {
                args.Add("--avatar-name");
                args.Add(chosenName);
            }
            if (!string.IsNullOrWhiteSpace(prof.FaceBlendshapesAnim))
            {
                args.Add("--face-anim");
                args.Add(prof.FaceBlendshapesAnim);
            }

            return BuildExecutionSpec(
                paths, paths.BackendMode, "scripts/common_tools/universal_gtav_builder.py", args);
        }

        private static string BuildSlotJsonEntry(ProtagonistAvatarSlot slot, string targetPed, int sharedSecPx, bool useWsl)
        {
            Vrc2GtavSlotProfile prof = slot.Profile ?? new Vrc2GtavSlotProfile();
            string normSrc = NormalizeBackendPath(slot.Avatar?.SourcePath, useWsl);
            string avName = !string.IsNullOrWhiteSpace(prof.AvatarNameOverride)
                ? prof.AvatarNameOverride.Trim()
                : (slot.Avatar?.AvatarName ?? string.Empty);
            string bsMode = SourceModes[Mathf.Clamp(prof.BlendshapesSourceIdx, 0, SourceModes.Length - 1)];
            string pbMode = SourceModes[Mathf.Clamp(prof.PhysbonesSourceIdx, 0, SourceModes.Length - 1)];

            var fields = new List<string>
            {
                "\"target_ped\": \"" + EscapeJson(targetPed) + "\"",
                "\"source\": \"" + EscapeJson(normSrc) + "\"",
                "\"avatar_name\": \"" + EscapeJson(avName) + "\"",
                "\"atlas_size\": " + GetAtlasResolution(prof).ToString(CultureInfo.InvariantCulture),
                "\"normal_size\": " + GetNormalResolution(prof).ToString(CultureInfo.InvariantCulture),
                "\"secondary_atlas_size\": " + sharedSecPx.ToString(CultureInfo.InvariantCulture),
                "\"import_face_blendshapes\": " + (prof.ImportFaceBlendshapes ? "true" : "false"),
                "\"import_body_blendshapes\": " + (prof.ImportBodyBlendshapes ? "true" : "false"),
                "\"eye_blink\": " + (prof.EyeBlink ? "true" : "false"),
                "\"force_blink\": " + (prof.EyeBlink && prof.ForceBlink ? "true" : "false"),
                "\"mouth_open_strength\": " + Mathf.Clamp01(prof.MouthOpenStrength).ToString("0.00", CultureInfo.InvariantCulture),
                "\"blood_decals\": " + (prof.BloodDecals ? "true" : "false"),
                "\"physbone_colliders\": " + (prof.PhysBoneColliders ? "true" : "false"),
                "\"outline_hull\": " + (prof.OutlineHull ? "1.0" : "0.0"),
                "\"blendshapes_source\": \"" + bsMode + "\"",
                "\"physbones_source\": \"" + pbMode + "\"",
                "\"blendshapes_cfg\": \"" + EscapeJson(NormalizeBackendPath(prof.BlendshapesCfg, useWsl)) + "\"",
                "\"face_anim\": \"" + EscapeJson(NormalizeBackendPath(prof.FaceBlendshapesAnim, useWsl)) + "\"",
                "\"physbones_cfg\": \"" + EscapeJson(NormalizeBackendPath(prof.PhysbonesCfg, useWsl)) + "\"",
                "\"physbones_marshmallow\": " + (prof.PhysbonesMarshmallowOff ? "false" : (prof.PhysbonesMarshmallow ? "true" : "null")),
                "\"force_reextract\": " + (prof.ForceReextract ? "true" : "false")
            };
            if (prof.IdleMouthChosen)
                fields.Add("\"disable_idle_mouth_open\": " + (prof.DisableIdleMouthOpen ? "true" : "false"));
            if (prof.EyeBlink && prof.EyeBlinkStrength > 0.01f)
            {
                fields.Add("\"eye_blink_strength\": " + prof.EyeBlinkStrength.ToString("0.00", CultureInfo.InvariantCulture));
            }
            var texOvr = slot.Textures?.BuildTextureOverridesMap();
            if (texOvr != null && texOvr.Count > 0)
            {
                var texItems = new List<string>(texOvr.Count);
                foreach (var pair in texOvr)
                {
                    if (string.IsNullOrWhiteSpace(pair.Key) || string.IsNullOrWhiteSpace(pair.Value)) continue;
                    string texArg = NormalizeBackendPath(pair.Value, useWsl);
                    texItems.Add("\"" + EscapeJson(pair.Key) + "\": \"" + EscapeJson(string.IsNullOrEmpty(texArg) ? pair.Value : texArg) + "\"");
                }
                if (texItems.Count > 0) fields.Add("\"texture_overrides\": {" + string.Join(", ", texItems) + "}");
            }
            var animOverrides = new List<string>();
            if (Vrc2GtavStoryNpcs.IsStoryModel(targetPed))
            {
                // No menu for a story character: only its looping accessories travel, so hidden outfit pieces stay out.
                AddJsonPathPair(animOverrides, "ndmf_bake", Vrc2GtavNdmfBake.BakeForExport(slot.Avatar, prof, true), useWsl);
                fields.Add("\"animator_layers\": {\"export\": false, \"layer_overrides\": {" + string.Join(", ", animOverrides) + "}}");
                return "    {" + string.Join(", ", fields) + "}";
            }
            AddJsonPathPair(animOverrides, "fx", ResolveAnimatorPath(prof.FxControllerObj, prof.FxControllerPath), useWsl);
            AddJsonPathPair(animOverrides, "gesture", ResolveAnimatorPath(prof.GestureControllerObj, prof.GestureControllerPath), useWsl);
            AddJsonPathPair(animOverrides, "action", ResolveAnimatorPath(prof.ActionControllerObj, prof.ActionControllerPath), useWsl);
            AddJsonPathPair(animOverrides, "base", ResolveAnimatorPath(prof.BaseControllerObj, prof.BaseControllerPath), useWsl);
            AddJsonPathPair(animOverrides, "additive", ResolveAnimatorPath(prof.AdditiveControllerObj, prof.AdditiveControllerPath), useWsl);
            AddJsonPathPair(animOverrides, "expressions_menu", ResolveAnimatorPath(prof.ExpressionsMenuObj, prof.ExpressionsMenuPath), useWsl);
            AddJsonPathPair(animOverrides, "expression_parameters", ResolveAnimatorPath(prof.ExpressionParametersObj, prof.ExpressionParametersPath), useWsl);
            AddJsonPathPair(animOverrides, "ndmf_bake", Vrc2GtavNdmfBake.BakeForExport(slot.Avatar, prof), useWsl);
            string animEnabledJson = string.Format(
                CultureInfo.InvariantCulture,
                "{{\"fx\": {0}, \"gesture\": {1}, \"action\": {2}, \"base\": {3}, \"additive\": {4}}}",
                prof.EnableFxLayer ? "true" : "false",
                prof.EnableGestureLayer ? "true" : "false",
                prof.EnableActionLayer ? "true" : "false",
                prof.EnableBaseLayer ? "true" : "false",
                prof.EnableAdditiveLayer ? "true" : "false");
            fields.Add(
                "\"animator_layers\": {\"export\": " + (prof.ExportAnimatorLayers ? "true" : "false")
                + ", \"layer_enabled\": " + animEnabledJson
                + ", \"layer_overrides\": {" + string.Join(", ", animOverrides) + "}}");
            return "    {" + string.Join(", ", fields) + "}";
        }

        private static void AddJsonPathPair(List<string> pairs, string keyName, string rawPath, bool useWsl)
        {
            if (string.IsNullOrWhiteSpace(rawPath)) return;
            string norm = NormalizeBackendPath(rawPath, useWsl);
            pairs.Add("\"" + EscapeJson(keyName) + "\": \"" + EscapeJson(string.IsNullOrEmpty(norm) ? rawPath : norm) + "\"");
        }

        public static ExecutionCommandSpec BuildMultiSlotExportCommand(
            Vrc2GtavToolPaths paths,
            IList<ProtagonistAvatarSlot> activeSlots,
            Vrc2GtavExportOptions opts,
            UiLanguageMode langMode,
            bool writeManifest = false)
        {
            bool useWsl = Vrc2GtavConfigDiscovery.DetermineShouldUseWsl(paths, paths.BackendMode);
            string baseRepo = useWsl ? paths.RepoRoot : Vrc2GtavIniAndWsl.SanitizePathForWindows(paths.RepoRoot);
            string cfgDir = string.IsNullOrWhiteSpace(baseRepo) ? Path.GetTempPath() : Path.Combine(baseRepo, "configs");
            string slotsJsonPath = Path.Combine(cfgDir, "active_multi_slots.json");
            int sharedSecPx = GetSecondaryResolution(opts.Shared);

            if (writeManifest && activeSlots != null && activeSlots.Count > 0)
            {
                var slotRows = new List<string>(activeSlots.Count);
                for (int i = 0; i < activeSlots.Count; i++)
                {
                    // a story character is two models (gameplay and cutscene) built from the same tab
                    foreach (string model in Vrc2GtavStoryNpcs.ModelsFor(activeSlots[i].PedModel))
                        slotRows.Add(BuildSlotJsonEntry(activeSlots[i], model, sharedSecPx, useWsl));
                }
                Directory.CreateDirectory(cfgDir);
                File.WriteAllText(slotsJsonPath, "{\n  \"slots\": [\n" + string.Join(",\n", slotRows) + "\n  ]\n}\n");
            }

            var args = new List<string>
            {
                "--slots-json", slotsJsonPath,
                "--lang", Vrc2GtavLocalization.ToCliLanguageArg(langMode)
            };
            if (sharedSecPx > 0) { args.Add("--secondary-atlas-size"); args.Add(sharedSecPx.ToString(CultureInfo.InvariantCulture)); }
            if (!opts.DeployToMods) args.Add("--no-deploy");
            if (opts.NoBackup) args.Add("--no-backup");
            return BuildExecutionSpec(paths, paths.BackendMode, "scripts/common_tools/universal_gtav_builder.py", args);
        }

        public static ExecutionCommandSpec BuildRestoreCommand(
            Vrc2GtavToolPaths paths, UiLanguageMode langMode, string pedCsvOrAll, bool noBackup = false)
        {
            var args = new List<string> { "--lang", Vrc2GtavLocalization.ToCliLanguageArg(langMode) };
            if (noBackup) args.Add("--no-backup");
            if (string.Equals(pedCsvOrAll, "all", StringComparison.OrdinalIgnoreCase)) args.Add("--restore-all");
            else { args.Add("--restore-peds"); args.Add(pedCsvOrAll ?? string.Empty); }
            return BuildExecutionSpec(paths, paths.BackendMode, "scripts/common_tools/universal_gtav_builder.py", args);
        }

        public static ExecutionCommandSpec BuildExecutionSpec(
            Vrc2GtavToolPaths paths, BackendExecutionMode mode, string scriptRelativeToRepo, IReadOnlyList<string> args)
        {
            bool useWsl = Vrc2GtavConfigDiscovery.DetermineShouldUseWsl(paths, mode);
            string winRepo = useWsl ? paths.RepoRoot : Vrc2GtavIniAndWsl.SanitizePathForWindows(paths.RepoRoot);
            string winScript = string.IsNullOrWhiteSpace(winRepo)
                ? scriptRelativeToRepo
                : Path.GetFullPath(Path.Combine(winRepo, scriptRelativeToRepo));
            string scriptArg = useWsl ? Vrc2GtavIniAndWsl.ToWslPathIfWindows(winScript) : winScript;

            var fullArgs = new List<string> { "-u", scriptArg };
            if (args != null)
            {
                for (int i = 0; i < args.Count; i++) fullArgs.Add(args[i]);
            }
            return BuildPythonCommandSpec(paths, mode, fullArgs);
        }

        public static ExecutionCommandSpec BuildPythonCommandSpec(
            Vrc2GtavToolPaths paths, BackendExecutionMode mode, IReadOnlyList<string> pythonArgs)
        {
            bool useWsl = Vrc2GtavConfigDiscovery.DetermineShouldUseWsl(paths, mode);
            if (!useWsl)
            {
                string winRepo = Vrc2GtavIniAndWsl.SanitizePathForWindows(paths.RepoRoot);
                string pyExe = Vrc2GtavIniAndWsl.SanitizePathForWindows(paths.PythonExe);
                if (string.IsNullOrWhiteSpace(pyExe))
                {
                    pyExe = Vrc2GtavConfigDiscovery.DetectPython(winRepo, BackendExecutionMode.WindowsNative, false);
                }
                if (string.IsNullOrWhiteSpace(pyExe)) pyExe = "python";

                string errMsg = string.Empty;
                var quoted = new List<string>(pythonArgs.Count);
                for (int i = 0; i < pythonArgs.Count; i++)
                {
                    string raw = pythonArgs[i] ?? string.Empty;
                    string argVal = raw;
                    if (Vrc2GtavIniAndWsl.IsWslMountPath(raw))
                    {
                        argVal = Vrc2GtavIniAndWsl.SanitizePathForWindows(raw);
                    }
                    else if (Vrc2GtavIniAndWsl.IsLinuxStylePath(raw))
                    {
                        errMsg = raw;
                        argVal = string.Empty;
                    }
                    else
                    {
                        int eqIdx = raw.IndexOf('=');
                        if (eqIdx > 0)
                        {
                            string rhs = raw.Substring(eqIdx + 1);
                            if (Vrc2GtavIniAndWsl.IsWslMountPath(rhs))
                                argVal = raw.Substring(0, eqIdx + 1) + Vrc2GtavIniAndWsl.SanitizePathForWindows(rhs);
                            else if (Vrc2GtavIniAndWsl.IsLinuxStylePath(rhs))
                            {
                                errMsg = rhs;
                                argVal = string.Empty;
                            }
                        }
                    }
                    quoted.Add(Vrc2GtavIniAndWsl.QuoteWindowsArg(argVal));
                }
                string joinedArgs = string.Join(" ", quoted);
                return new ExecutionCommandSpec
                {
                    FileName = pyExe,
                    Arguments = joinedArgs,
                    WorkingDirectory = winRepo,
                    UsesWsl = false,
                    PreviewCommand = Vrc2GtavIniAndWsl.QuoteWindowsArg(pyExe) + " " + joinedArgs,
                    ValidationError = errMsg
                };
            }

            string wslPy = Vrc2GtavIniAndWsl.IsLinuxStylePath(paths.PythonExe)
                ? paths.PythonExe
                : Vrc2GtavIniAndWsl.DetectWslPython(paths.RepoRoot);
            if (string.IsNullOrEmpty(wslPy)) wslPy = "python3";

            var wslParts = new List<string> { "-e", Vrc2GtavIniAndWsl.QuoteWindowsArg(wslPy) };
            for (int i = 0; i < pythonArgs.Count; i++)
            {
                wslParts.Add(Vrc2GtavIniAndWsl.QuoteWindowsArg(Vrc2GtavIniAndWsl.ConvertArgPathForWsl(pythonArgs[i])));
            }
            string wslArgs = string.Join(" ", wslParts);
            return new ExecutionCommandSpec
            {
                FileName = "wsl.exe",
                Arguments = wslArgs,
                WorkingDirectory = paths.RepoRoot,
                UsesWsl = true,
                PreviewCommand = "wsl.exe " + wslArgs,
                ValidationError = string.Empty
            };
        }

        public static List<ProcessStepRequest> BuildDownloadAndSetupSteps(
            Vrc2GtavToolPaths paths,
            UiLanguageMode langMode,
            bool fullSetupWithGtav)
        {
            var steps = new List<ProcessStepRequest>();
            bool useWsl = Vrc2GtavConfigDiscovery.DetermineShouldUseWsl(paths, paths.BackendMode);
            string safeRepo = useWsl ? paths.RepoRoot : Vrc2GtavIniAndWsl.SanitizePathForWindows(paths.RepoRoot);
            string reqPath = Path.Combine(safeRepo, "requirements.txt");
            if (File.Exists(reqPath))
            {
                var pipArgs = new List<string> { "-m", "pip", "install", "--disable-pip-version-check", "-r", reqPath };
                steps.Add(new ProcessStepRequest
                {
                    StepTitle = "Python packages (requirements.txt)",
                    Command = BuildPythonCommandSpec(paths, paths.BackendMode, pipArgs)
                });
            }

            string cliLang = Vrc2GtavLocalization.ToCliLanguageArg(langMode);
            if (fullSetupWithGtav)
            {
                Vrc2GtavConfigDiscovery.SaveToConfig(safeRepo, paths, cliLang);
                var setupArgs = new List<string>
                {
                    "--setup", "--non-interactive",
                    "--download-blender", "--download-rage",
                    "--lang", cliLang,
                    "--gtav-root", useWsl ? paths.GtavRoot : Vrc2GtavIniAndWsl.SanitizePathForWindows(paths.GtavRoot),
                    "--unity-assets", Vrc2GtavConfigDiscovery.GetDefaultUnityAssetsPath()
                };
                if (Vrc2GtavConfigDiscovery.IsValidBlender(paths.BlenderExe))
                {
                    setupArgs.Add("--blender");
                    setupArgs.Add(paths.BlenderExe);
                }
                if (Vrc2GtavConfigDiscovery.IsValidRage(paths.RageExe, paths.BackendMode))
                {
                    setupArgs.Add("--rage");
                    setupArgs.Add(paths.RageExe);
                }
                if (!useWsl && Vrc2GtavConfigDiscovery.IsValidPython(paths.PythonExe, paths.BackendMode, out _))
                {
                    setupArgs.Add("--python");
                    setupArgs.Add(paths.PythonExe);
                }
                steps.Add(new ProcessStepRequest
                {
                    StepTitle = Vrc2GtavLocalization.Get(langMode, "tools.download_setup"),
                    Command = BuildExecutionSpec(paths, paths.BackendMode, "run_mod_manager.py", setupArgs)
                });
            }
            else
            {
                var toolsOnlyPy = new List<string>
                {
                    "-c",
                    "from scripts.common_tools import avatar_archive_helper as a; a.download_and_install_blender(); a.download_and_install_rage()"
                };
                steps.Add(new ProcessStepRequest
                {
                    StepTitle = "Download Blender + rage-cli",
                    Command = BuildPythonCommandSpec(paths, paths.BackendMode, toolsOnlyPy)
                });
            }
            return steps;
        }

        public static void LoadEditorState(
            string prefix, Vrc2GtavToolPaths paths, out UiLanguageMode lang, out bool autoSave, Vrc2GtavExportOptions opts = null)
        {
            lang = (UiLanguageMode)EditorPrefs.GetInt(prefix + "Language", 0);
            autoSave = EditorPrefs.GetBool(prefix + "AutoSave", true);
            paths.RepoRoot = EditorPrefs.GetString(prefix + "RepoRoot", string.Empty);
            paths.RepoRootManualOverride = EditorPrefs.GetBool(prefix + "RepoRootManual", false);
            paths.GtavRoot = EditorPrefs.GetString(prefix + "GtavRoot", string.Empty);
            paths.BlenderExe = EditorPrefs.GetString(prefix + "BlenderExe", string.Empty);
            paths.RageExe = EditorPrefs.GetString(prefix + "RageExe", string.Empty);
            paths.PythonExe = EditorPrefs.GetString(prefix + "PythonExe", string.Empty);
            paths.BackendMode = (BackendExecutionMode)EditorPrefs.GetInt(prefix + "BackendMode", 0);

            string bundledToolchain = Vrc2GtavConfigDiscovery.GetBundledToolchainRoot();
            bool migratedToBundled = EditorPrefs.GetBool(prefix + "PreferBundledToolchain", false);
            if ((!migratedToBundled || !paths.RepoRootManualOverride) && Vrc2GtavConfigDiscovery.IsValidRepoRoot(bundledToolchain))
            {
                paths.RepoRootManualOverride = false;
                if (!string.Equals(paths.RepoRoot?.TrimEnd('\\', '/'), bundledToolchain.TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase))
                {
                    paths.RepoRoot = bundledToolchain;
                    paths.RageExe = string.Empty;
                }
                EditorPrefs.SetBool(prefix + "PreferBundledToolchain", true);
            }
            if (opts != null)
            {
                opts.PerProtagonistSlots = EditorPrefs.GetBool(prefix + "PerProtagonistSlots", false);
                opts.StoryNpcs.Clear();
                foreach (string key in EditorPrefs.GetString(prefix + "StoryNpcs", string.Empty).Split(','))
                {
                    if (Vrc2GtavStoryNpcs.Find(key) != null) opts.StoryNpcs.Add(key);
                }
                opts.Shared.EyeBlinkStrength = Mathf.Clamp01(EditorPrefs.GetFloat(prefix + "EyeBlinkStrength", 0f));
                opts.Shared.MouthOpenStrength = Mathf.Clamp01(EditorPrefs.GetFloat(prefix + "MouthOpenStrength", 0.70f));
                opts.Shared.DisableIdleMouthOpen = EditorPrefs.GetBool(prefix + "DisableIdleMouthOpen", true);
                opts.Shared.IdleMouthChosen = EditorPrefs.GetBool(prefix + "IdleMouthChosen", false);
                opts.Shared.FaceBlendshapesAnim = EditorPrefs.GetString(prefix + "FaceBlendshapesAnim", string.Empty);
                opts.Shared.AtlasResolutionIdx = EditorPrefs.GetInt(prefix + "AtlasResIdx", 2);
                opts.Shared.NormalResolutionIdx = EditorPrefs.GetInt(prefix + "NormalResIdx", 0);
                opts.Shared.SecondaryResolutionIdx = EditorPrefs.GetInt(prefix + "SecondaryResIdx", 0);
                opts.Shared.ExportAnimatorLayers = EditorPrefs.GetBool(prefix + "ExportAnimatorLayers", true);
                opts.Shared.EnableFxLayer = EditorPrefs.GetBool(prefix + "EnableFxLayer", true);
                opts.Shared.EnableGestureLayer = EditorPrefs.GetBool(prefix + "EnableGestureLayer", true);
                opts.Shared.EnableActionLayer = EditorPrefs.GetBool(prefix + "EnableActionLayer", true);
                opts.Shared.EnableBaseLayer = EditorPrefs.GetBool(prefix + "EnableBaseLayer", false);
                opts.Shared.EnableAdditiveLayer = EditorPrefs.GetBool(prefix + "EnableAdditiveLayer", true);
            }
        }

        public static void SaveEditorState(
            string prefix, Vrc2GtavToolPaths paths, UiLanguageMode lang, bool autoSave, Vrc2GtavExportOptions opts = null)
        {
            EditorPrefs.SetInt(prefix + "Language", (int)lang);
            EditorPrefs.SetBool(prefix + "AutoSave", autoSave);
            EditorPrefs.SetString(prefix + "RepoRoot", paths.RepoRoot ?? string.Empty);
            EditorPrefs.SetBool(prefix + "RepoRootManual", paths.RepoRootManualOverride);
            EditorPrefs.SetString(prefix + "GtavRoot", paths.GtavRoot ?? string.Empty);
            EditorPrefs.SetString(prefix + "BlenderExe", paths.BlenderExe ?? string.Empty);
            EditorPrefs.SetString(prefix + "RageExe", paths.RageExe ?? string.Empty);
            EditorPrefs.SetString(prefix + "PythonExe", paths.PythonExe ?? string.Empty);
            EditorPrefs.SetInt(prefix + "BackendMode", (int)paths.BackendMode);
            if (opts != null)
            {
                EditorPrefs.SetBool(prefix + "PerProtagonistSlots", opts.PerProtagonistSlots);
                EditorPrefs.SetString(prefix + "StoryNpcs", string.Join(",", opts.StoryNpcs));
                EditorPrefs.SetFloat(prefix + "EyeBlinkStrength", Mathf.Clamp01(opts.Shared.EyeBlinkStrength));
                EditorPrefs.SetFloat(prefix + "MouthOpenStrength", Mathf.Clamp01(opts.Shared.MouthOpenStrength));
                EditorPrefs.SetBool(prefix + "DisableIdleMouthOpen", opts.Shared.DisableIdleMouthOpen);
                EditorPrefs.SetBool(prefix + "IdleMouthChosen", opts.Shared.IdleMouthChosen);
                EditorPrefs.SetString(prefix + "FaceBlendshapesAnim", opts.Shared.FaceBlendshapesAnim ?? string.Empty);
                EditorPrefs.SetInt(prefix + "AtlasResIdx", opts.Shared.AtlasResolutionIdx);
                EditorPrefs.SetInt(prefix + "NormalResIdx", opts.Shared.NormalResolutionIdx);
                EditorPrefs.SetInt(prefix + "SecondaryResIdx", opts.Shared.SecondaryResolutionIdx);
                EditorPrefs.SetBool(prefix + "ExportAnimatorLayers", opts.Shared.ExportAnimatorLayers);
                EditorPrefs.SetBool(prefix + "EnableFxLayer", opts.Shared.EnableFxLayer);
                EditorPrefs.SetBool(prefix + "EnableGestureLayer", opts.Shared.EnableGestureLayer);
                EditorPrefs.SetBool(prefix + "EnableActionLayer", opts.Shared.EnableActionLayer);
                EditorPrefs.SetBool(prefix + "EnableBaseLayer", opts.Shared.EnableBaseLayer);
                EditorPrefs.SetBool(prefix + "EnableAdditiveLayer", opts.Shared.EnableAdditiveLayer);
            }
        }
    }

    /// <summary>JSON handed to the Python exporter: the controllers, menu and parameters of an avatar AFTER NDMF ran on a clone.</summary>
    [Serializable]
    internal sealed class Vrc2GtavNdmfBakeInfo
    {
        public int schema = 1;
        public string avatar = string.Empty;
        public string[] slot_keys = new string[0];
        public string[] slot_paths = new string[0];
        public string expressions_menu = string.Empty;
        public string expression_parameters = string.Empty;
        public int stripped_optimizer_components;
        public Vrc2GtavAudioSourceInfo[] audio_sources = new Vrc2GtavAudioSourceInfo[0];
        public Vrc2GtavAudioFileInfo[] audio_files = new Vrc2GtavAudioFileInfo[0];
        public string pose_file = string.Empty;   // humanoid clips of the Action layer as Unity played them
        public Vrc2GtavLoopObjectInfo[] loop_items = new Vrc2GtavLoopObjectInfo[0];
        public string pose_shape_file = string.Empty;
        public Vrc2GtavToggleObjectInfo[] toggle_items = new Vrc2GtavToggleObjectInfo[0];
        public U2RParticleInfo[] particle_items = new U2RParticleInfo[0];
        public U2RColliderInfo[] collider_items = new U2RColliderInfo[0];   // VRCPhysBoneCollider shapes
        public U2RColliderLink[] collider_links = new U2RColliderLink[0];   // which PhysBone root collides with which of them
        public U2RClothInfo[] cloth_items = new U2RClothInfo[0];            // Unity Cloth components
        public U2RConstraintInfo[] constraint_items = new U2RConstraintInfo[0];  // Unity/VRC Constraints
        public string error = string.Empty;
    }

    /// <summary>
    /// Runs the avatar through NDMF (the same pass VRChat's upload runs: Modular Avatar, lilycalInventory, VRCFury hooks...) on a
    /// throw-away clone, so every plugin that generates animator layers, menus or parameters is honoured without re-implementing it.
    /// Optimisers (Avatar Optimizer) are stripped first: they would merge meshes and rename the paths the GTA export relies on.
    /// NDMF is reached by reflection, so the exporter still compiles when it is not installed.
    /// </summary>
    internal static class Vrc2GtavNdmfBake
    {
        private const string ProcessorTypeName = "nadena.dev.ndmf.AvatarProcessor";
        private const string OptimizerNamespace = "Anatawa12.AvatarOptimizer";
        // VRCAvatarDescriptor.AnimLayerType as serialised in `baseAnimationLayers[].type`
        private static readonly KeyValuePair<int, string>[] LayerSlots =
        {
            new KeyValuePair<int, string>(0, "base"),
            new KeyValuePair<int, string>(2, "additive"),
            new KeyValuePair<int, string>(3, "gesture"),
            new KeyValuePair<int, string>(4, "action"),
            new KeyValuePair<int, string>(5, "fx"),
        };

        public static bool IsAvailable()
        {
            return FindProcessMethod() != null;
        }

        /// <summary>Bakes the exported avatar when the profile asks for it; returns the info JSON path or "" (offline emulation is used then).</summary>
        public static string BakeForExport(ResolvedAvatarSource avatar, Vrc2GtavSlotProfile prof, bool loopsOnly = false, bool run = true)
        {
            if (prof == null || (!loopsOnly && !prof.ExportAnimatorLayers && !U2RClothExport.HasCloth(avatar?.ObjectRef as GameObject)) || !prof.BakeWithNdmf || !IsAvailable()) return string.Empty;
            GameObject source = avatar != null ? avatar.ObjectRef as GameObject : null;
            if (source == null) return string.Empty;
            string dir = Path.Combine(Path.GetDirectoryName(Application.dataPath) ?? string.Empty, "Temp", "Vrc2GtavNdmfBake");
            string json = Path.Combine(dir, source.name.Replace('/', '_').Replace('\\', '_') + ".json");
            if (!run) return json; // the window builds the command on every repaint: only Start really bakes
            Vrc2GtavMarshmallowInit.PrepareSource(source); // Marshmallow PB of the avatar of the user (Undo step, scene marked as changed)
            bool ok;
            string message;
            try
            {
                EditorUtility.DisplayProgressBar("VRC2GTAV", "NDMF: " + source.name, 0.5f);
                ok = Bake(source, json, out message);
            }
            finally
            {
                EditorUtility.ClearProgressBar();
            }
            if (!ok) Debug.LogWarning("[Vrc2Gtav] NDMF bake skipped (" + message + "); using the offline Modular Avatar emulation.");
            return ok ? json : string.Empty;
        }

        private static System.Reflection.MethodInfo FindProcessMethod()
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type procType = asm.GetType(ProcessorTypeName, false);
                if (procType == null) continue;
                return procType.GetMethod("ProcessAvatar", new[] { typeof(GameObject) });
            }
            return null;
        }

        /// <summary>Bakes `avatar` and writes the info JSON to `jsonPath`; returns true when NDMF produced usable output.</summary>
        public static bool Bake(GameObject avatar, string jsonPath, out string message)
        {
            var info = new Vrc2GtavNdmfBakeInfo { avatar = avatar != null ? avatar.name : string.Empty };
            message = string.Empty;
            System.Reflection.MethodInfo process = FindProcessMethod();
            if (avatar == null) message = "no avatar object";
            else if (process == null) message = "NDMF is not installed";
            if (!string.IsNullOrEmpty(message))
            {
                info.error = message;
                WriteInfo(jsonPath, info);
                return false;
            }

            GameObject clone = UnityEngine.Object.Instantiate(avatar);
            clone.name = avatar.name;
            clone.SetActive(true);  // as on a VRChat upload; an Animator on an inactive copy moves nothing
            try
            {
                Vrc2GtavMarshmallowInit.PrepareClone(clone); // a Marshmallow PB component nobody opened would stop NDMF
                foreach (Component comp in clone.GetComponentsInChildren<Component>(true))
                {
                    string ns = comp != null ? comp.GetType().Namespace : null;
                    if (ns == null || !ns.StartsWith(OptimizerNamespace, StringComparison.Ordinal)) continue;
                    UnityEngine.Object.DestroyImmediate(comp);
                    info.stripped_optimizer_components++;
                }
                var renderSnapshot = Vrc2GtavLoopMotion.SnapshotRenderers(clone);
                process.Invoke(null, new object[] { clone });
                AssetDatabase.SaveAssets();
                string outDir = Path.GetDirectoryName(jsonPath) ?? string.Empty;
                var poseClips = new List<Vrc2GtavPoseClipRef>();
                info.pose_shape_file = U2RPoseShapeExport.Capture(clone, Path.Combine(outDir, info.avatar + "_pose_shapes.bin"));
                CollectOutputs(clone, info, outDir, poseClips);
                Vrc2GtavLoopMotion.CollectAnimatedObjects(clone, renderSnapshot, out info.loop_items, out info.toggle_items);
                try
                {
                    Vrc2GtavAudioExport.Collect(clone, outDir, out info.audio_sources, out info.audio_files);
                }
                catch (Exception audioEx)
                {
                    Debug.LogWarning("[Vrc2Gtav] Audio export skipped: " + audioEx.Message);
                }
                try
                {
                    info.particle_items = U2RParticleExport.Collect(clone);
                }
                catch (Exception particleEx)
                {
                    Debug.LogWarning("[Vrc2Gtav] Particle export skipped: " + particleEx.Message);
                }
                try
                {
                    U2RColliderExport.Collect(clone, out info.collider_items, out info.collider_links);
                }
                catch (Exception colliderEx)
                {
                    Debug.LogWarning("[Vrc2Gtav] PhysBone collider export skipped: " + colliderEx.Message);
                }
                info.cloth_items = U2RClothExport.Collect(clone);
                try
                {
                    info.constraint_items = U2RConstraintExport.Collect(clone);
                }
                catch (Exception constraintEx)
                {
                    Debug.LogWarning("[Vrc2Gtav] Constraint export skipped: " + constraintEx.Message);
                }
                try  // last: it leaves the clone posed
                {
                    info.pose_file = Vrc2GtavPoseExport.Export(clone, poseClips, Path.Combine(outDir, info.avatar + "_poses.u2rp"));
                }
                catch (Exception poseEx)
                {
                    Debug.LogWarning("[Vrc2Gtav] Pose sampling failed, the muscle approximation is used: " + poseEx);
                }
                if (info.slot_keys.Length == 0 && string.IsNullOrEmpty(info.expressions_menu))
                    message = "NDMF produced no controllers or menu";
            }
            catch (Exception ex)
            {
                Exception root = ex is System.Reflection.TargetInvocationException && ex.InnerException != null ? ex.InnerException : ex;
                message = root.GetType().Name + ": " + root.Message;
                info.error = message;
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(clone);
            }
            WriteInfo(jsonPath, info);
            return string.IsNullOrEmpty(message);
        }

        /// <summary>
        /// NDMF stores what it generates as binary sub-assets of container files the Python side cannot read. Each output is
        /// therefore re-saved as ONE text file holding the object plus everything generated that it references (the object
        /// itself is written first); assets that live in the project stay ordinary guid references.
        /// </summary>
        private static string ExportAsText(UnityEngine.Object root, string outFile, List<Vrc2GtavPoseClipRef> clipRefs = null)
        {
            if (root == null) return string.Empty;
            // Walk the serialized references (CollectDependencies misses the sub-objects of an AnimatorController).
            var objects = new List<UnityEngine.Object> { root };
            var seen = new HashSet<UnityEngine.Object> { root };
            for (int idx = 0; idx < objects.Count; idx++)
            {
                if (objects[idx] is AnimationClip) continue; // curves hold no generated assets and are huge to iterate
                using (var so = new SerializedObject(objects[idx]))
                {
                    SerializedProperty it = so.GetIterator();
                    while (it.Next(true))
                    {
                        if (it.propertyType != SerializedPropertyType.ObjectReference) continue;
                        UnityEngine.Object dep = it.objectReferenceValue;
                        if (dep == null || !seen.Add(dep) || dep is GameObject || dep is Component || dep is MonoScript) continue;
                        string depPath = AssetDatabase.GetAssetPath(dep);
                        bool generated = string.IsNullOrEmpty(depPath) || depPath.Contains("__Generated") || depPath.Contains("GeneratedAssets");
                        string typeName = dep.GetType().Name;
                        if (!generated && clipRefs != null && dep is AnimationClip projectClip
                            && AssetDatabase.TryGetGUIDAndLocalFileIdentifier(projectClip, out string clipGuid, out long clipId))
                            clipRefs.Add(new Vrc2GtavPoseClipRef { clip = projectClip, guid = clipGuid, fileId = clipId });
                        if (!generated || typeName == "SubAssetContainer" || typeName == "GeneratedAssets") continue;
                        objects.Add(dep);
                    }
                }
            }
            // The text file numbers its objects in list order: that is how the Python side will name a generated clip
            for (int idx = 0; clipRefs != null && idx < objects.Count; idx++)
                if (objects[idx] is AnimationClip generatedClip)
                    clipRefs.Add(new Vrc2GtavPoseClipRef { clip = generatedClip, guid = string.Empty, fileId = idx + 1 });
            // Unity refuses to write objects that are already persistent, so every object is cloned in memory and the
            // references between the clones are re-pointed before the single text file is written.
            var map = new Dictionary<UnityEngine.Object, UnityEngine.Object>();
            var clones = new List<UnityEngine.Object>(objects.Count);
            foreach (UnityEngine.Object original in objects)
            {
                UnityEngine.Object copy = UnityEngine.Object.Instantiate(original);
                copy.name = original.name;
                map[original] = copy;
                clones.Add(copy);
            }
            try
            {
                U2RPoseShapeExport.Decorate(map);   // blendshapes standing in for the bones the game has not
                foreach (UnityEngine.Object copy in clones) RemapReferences(copy, map);
                Directory.CreateDirectory(Path.GetDirectoryName(outFile) ?? string.Empty);
                UnityEditorInternal.InternalEditorUtility.SaveToSerializedFileAndForget(clones.ToArray(), outFile, true);
            }
            finally
            {
                foreach (UnityEngine.Object copy in clones) if (copy != null) UnityEngine.Object.DestroyImmediate(copy);
            }
            return File.Exists(outFile) ? outFile : string.Empty;
        }

        private static void RemapReferences(UnityEngine.Object copy, Dictionary<UnityEngine.Object, UnityEngine.Object> map)
        {
            if (copy is AnimationClip) return;
            using (var so = new SerializedObject(copy))
            {
                bool changed = false;
                SerializedProperty it = so.GetIterator();
                while (it.Next(true))
                {
                    if (it.propertyType != SerializedPropertyType.ObjectReference) continue;
                    UnityEngine.Object target = it.objectReferenceValue;
                    if (target == null || !map.TryGetValue(target, out UnityEngine.Object mapped)) continue;
                    it.objectReferenceValue = mapped;
                    changed = true;
                }
                if (changed) so.ApplyModifiedPropertiesWithoutUndo();
            }
        }

        private static void CollectOutputs(GameObject clone, Vrc2GtavNdmfBakeInfo info, string outDir, List<Vrc2GtavPoseClipRef> poseClips)
        {
            Component descriptor = null;
            foreach (Component comp in clone.GetComponentsInChildren<Component>(true))
            {
                if (comp == null || comp.GetType().Name != "VRCAvatarDescriptor") continue;
                descriptor = comp;
                break;
            }
            if (descriptor == null) return;
            var keys = new List<string>();
            var paths = new List<string>();
            using (var so = new SerializedObject(descriptor))
            {
                SerializedProperty layers = so.FindProperty("baseAnimationLayers");
                for (int i = 0; layers != null && layers.isArray && i < layers.arraySize; i++)
                {
                    SerializedProperty entry = layers.GetArrayElementAtIndex(i);
                    SerializedProperty typeProp = entry.FindPropertyRelative("type");
                    SerializedProperty isDefault = entry.FindPropertyRelative("isDefault");
                    SerializedProperty ctrlProp = entry.FindPropertyRelative("animatorController");
                    if (typeProp == null || ctrlProp == null || (isDefault != null && isDefault.boolValue)) continue;
                    foreach (var slot in LayerSlots)
                    {
                        if (slot.Key != typeProp.intValue) continue;
                        string path = ExportAsText(ctrlProp.objectReferenceValue, Path.Combine(outDir, info.avatar + "_" + slot.Value + ".asset"),
                            slot.Value == "action" ? poseClips : null);
                        if (string.IsNullOrEmpty(path)) continue;
                        keys.Add(slot.Value);
                        paths.Add(path);
                    }
                }
                SerializedProperty menu = so.FindProperty("expressionsMenu");
                SerializedProperty prms = so.FindProperty("expressionParameters");
                if (menu != null) info.expressions_menu = ExportAsText(menu.objectReferenceValue, Path.Combine(outDir, info.avatar + "_menu.asset"));
                if (prms != null) info.expression_parameters = ExportAsText(prms.objectReferenceValue, Path.Combine(outDir, info.avatar + "_params.asset"));
            }
            info.slot_keys = keys.ToArray();
            info.slot_paths = paths.ToArray();
        }

        private static void WriteInfo(string jsonPath, Vrc2GtavNdmfBakeInfo info)
        {
            string dir = Path.GetDirectoryName(jsonPath);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            File.WriteAllText(jsonPath, JsonUtility.ToJson(info, true));
        }

        [Serializable]
        private sealed class BatchJob
        {
            public string scene = string.Empty;
            public string prefab = string.Empty;   // instead of a scene: a prefab put into a new empty scene (nothing is saved)
            public string avatar = string.Empty;
            public string output = string.Empty;
        }

        [Serializable]
        private sealed class BatchJobList
        {
            public BatchJob[] jobs = new BatchJob[0];
        }

        /// <summary>
        /// Headless entry: -executeMethod Vrc2Gtav.Editor.Vrc2GtavNdmfBake.BatchRun -vrc2gtavJobs jobs.json
        /// (jobs.json = {"jobs": [{"scene": "Assets/X.unity", "avatar": "Name", "output": "bake.json"}, ...]}; UTF-8, so avatar names may be Japanese).
        /// A job may carry "prefab": "Assets/X.prefab" instead of "scene": the prefab is instantiated alone into a new empty scene.
        /// </summary>
        public static void BatchRun()
        {
            string[] args = Environment.GetCommandLineArgs();
            int code = 0;
            try
            {
                BatchJobList list = JsonUtility.FromJson<BatchJobList>(File.ReadAllText(ArgValue(args, "-vrc2gtavJobs")));
                foreach (BatchJob job in list.jobs)
                {
                    GameObject avatar = null;
                    if (!string.IsNullOrEmpty(job.prefab))
                    {
                        UnityEditor.SceneManagement.EditorSceneManager.NewScene(
                            UnityEditor.SceneManagement.NewSceneSetup.EmptyScene, UnityEditor.SceneManagement.NewSceneMode.Single);
                        var asset = AssetDatabase.LoadAssetAtPath<GameObject>(job.prefab);
                        if (asset != null) avatar = PrefabUtility.InstantiatePrefab(asset) as GameObject;
                    }
                    else
                    {
                        UnityEditor.SceneManagement.EditorSceneManager.OpenScene(job.scene);
                        foreach (GameObject root in UnityEngine.SceneManagement.SceneManager.GetActiveScene().GetRootGameObjects())
                        {
                            if (root.name == job.avatar) { avatar = root; break; }
                        }
                    }
                    bool ok = Bake(avatar, job.output, out string message);
                    Debug.Log("[Vrc2Gtav] NDMF bake '" + job.avatar + "' " + (ok ? "ok" : "failed: " + message) + " -> " + job.output);
                    if (!ok) code = 2;
                }
            }
            catch (Exception ex)
            {
                Debug.LogError("[Vrc2Gtav] NDMF bake crashed: " + ex);
                code = 1;
            }
            EditorApplication.Exit(code);
        }

        /// <summary>
        /// Headless entry: -executeMethod Vrc2Gtav.Editor.Vrc2GtavNdmfBake.BuildPrefabScene -vrc2gtavScene Assets/New.unity
        /// -vrc2gtavPrefabs "Assets/A.prefab|Assets/B.prefab". A NEW scene is made with every prefab placed in it (1.5 m apart, unpacked) and saved;
        /// existing scenes are never opened or changed. The builders read scenes, so this is how an avatar prefab is taken "from scratch".
        /// </summary>
        public static void BuildPrefabScene()
        {
            string[] args = Environment.GetCommandLineArgs();
            int code = 0;
            try
            {
                string scenePath = ArgValue(args, "-vrc2gtavScene");
                string[] prefabs = ArgValue(args, "-vrc2gtavPrefabs").Split(new[] { '|' }, StringSplitOptions.RemoveEmptyEntries);
                if (string.IsNullOrEmpty(scenePath) || prefabs.Length == 0 || File.Exists(scenePath)) throw new InvalidOperationException("needs a new scene path and prefabs");
                var scene = UnityEditor.SceneManagement.EditorSceneManager.NewScene(
                    UnityEditor.SceneManagement.NewSceneSetup.EmptyScene, UnityEditor.SceneManagement.NewSceneMode.Single);
                for (int index = 0; index < prefabs.Length; index++)
                {
                    var asset = AssetDatabase.LoadAssetAtPath<GameObject>(prefabs[index]);
                    if (asset == null) throw new FileNotFoundException(prefabs[index]);
                    var instance = PrefabUtility.InstantiatePrefab(asset) as GameObject;
                    instance.transform.position = new Vector3(index * 1.5f, 0f, 0f);
                    PrefabUtility.UnpackPrefabInstance(instance, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);   // as the avatars of the project's scenes: the builders look for a root GameObject
                }
                if (!UnityEditor.SceneManagement.EditorSceneManager.SaveScene(scene, scenePath)) throw new IOException("could not save " + scenePath);
                Debug.Log("[Vrc2Gtav] Prefab scene saved: " + scenePath + " (" + prefabs.Length + " prefab(s))");
            }
            catch (Exception ex)
            {
                Debug.LogError("[Vrc2Gtav] Prefab scene failed: " + ex);
                code = 1;
            }
            EditorApplication.Exit(code);
        }
        private static string ArgValue(string[] args, string flag)
        {
            for (int i = 0; i + 1 < args.Length; i++)
                if (string.Equals(args[i], flag, StringComparison.OrdinalIgnoreCase)) return args[i + 1];
            return string.Empty;
        }
    }
}
