using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    internal static class Vrc2GtavIniAndWsl
    {
        public static bool IsLinuxStylePath(string path)
        {
            return !string.IsNullOrWhiteSpace(path) && path.TrimStart().StartsWith("/", StringComparison.Ordinal);
        }

        public static bool IsWslMountPath(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return false;
            string trimmed = path.Trim();
            return trimmed.StartsWith("/mnt/", StringComparison.OrdinalIgnoreCase)
                && trimmed.Length >= 6
                && char.IsLetter(trimmed[5])
                && (trimmed.Length == 6 || trimmed[6] == '/');
        }

        public static string SanitizePathForWindows(string value)
        {
            if (string.IsNullOrWhiteSpace(value)) return string.Empty;
            string trimmed = value.Trim();
            if (IsWslMountPath(trimmed))
            {
                char drive = char.ToUpperInvariant(trimmed[5]);
                string rest = trimmed.Length > 6 ? trimmed.Substring(6).Replace('/', '\\') : "\\";
                return drive + ":" + rest;
            }
            if (IsLinuxStylePath(trimmed) || trimmed.StartsWith("~/", StringComparison.Ordinal))
            {
                return string.Empty;
            }
            return trimmed.Replace('/', '\\');
        }

        public static string NormalizeSlashForBackend(string value, bool useWsl)
        {
            if (string.IsNullOrWhiteSpace(value)) return string.Empty;
            string trimmed = value.Trim();
            if (!useWsl) return SanitizePathForWindows(trimmed);
            return trimmed.StartsWith("/", StringComparison.Ordinal) ? trimmed : trimmed.Replace('/', '\\');
        }

        public static string ToWslPathIfWindows(string value)
        {
            if (string.IsNullOrWhiteSpace(value)) return value;
            string trimmed = value.Trim();
            if (trimmed.StartsWith("/", StringComparison.Ordinal)) return trimmed;
            if (trimmed.Length >= 3 && char.IsLetter(trimmed[0]) && trimmed[1] == ':' && (trimmed[2] == '\\' || trimmed[2] == '/'))
            {
                char drive = char.ToLowerInvariant(trimmed[0]);
                string rest = trimmed.Substring(2).Replace('\\', '/');
                return "/mnt/" + drive + rest;
            }
            return trimmed.Replace('\\', '/');
        }

        public static string ConvertArgPathForWsl(string arg)
        {
            if (string.IsNullOrWhiteSpace(arg)) return arg;
            if (arg.Length >= 3 && char.IsLetter(arg[0]) && arg[1] == ':' && (arg[2] == '\\' || arg[2] == '/'))
            {
                return ToWslPathIfWindows(arg);
            }
            return arg;
        }

        public static string QuoteWindowsArg(string arg)
        {
            if (arg == null) return "\"\"";
            if (arg.Length > 0 && arg.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) return arg;
            // CommandLineToArgvW rules: backslashes only escape before a quote, so a folder ending in '\' keeps its closing quote.
            var quotedArg = new StringBuilder("\"");
            int slashRun = 0;
            foreach (char argChar in arg)
            {
                if (argChar == '\\') { slashRun++; continue; }
                quotedArg.Append('\\', argChar == '"' ? slashRun * 2 + 1 : slashRun);
                quotedArg.Append(argChar);
                slashRun = 0;
            }
            return quotedArg.Append('\\', slashRun * 2).Append('"').ToString();
        }

        public static string DetectWslPython(string repoRoot)
        {
            if (!string.IsNullOrWhiteSpace(repoRoot))
            {
                string wslRepo = ToWslPathIfWindows(repoRoot);
                string localVenv = wslRepo.TrimEnd('/') + "/.venv/bin/python3";
                if (ProbeWslFileExists(localVenv)) return localVenv;
            }

            string pathPython = ProbeWslCommandOutput("command -v python3");
            return !string.IsNullOrEmpty(pathPython) ? pathPython : string.Empty;
        }

        public static bool ProbeWslFileExists(string linuxPath)
        {
            if (!IsLinuxStylePath(linuxPath)) return false;
            try
            {
                var info = new ProcessStartInfo
                {
                    FileName = "wsl.exe",
                    Arguments = "-e test -e " + QuoteWindowsArg(linuxPath),
                    UseShellExecute = false,
                    CreateNoWindow = true
                };
                using (Process proc = Process.Start(info))
                {
                    if (proc == null) return false;
                    proc.WaitForExit(3000);
                    return proc.HasExited && proc.ExitCode == 0;
                }
            }
            catch
            {
                return false;
            }
        }

        public static string ProbeWslCommandOutput(string bashCmd)
        {
            try
            {
                var info = new ProcessStartInfo
                {
                    FileName = "wsl.exe",
                    Arguments = "-e bash -c " + QuoteWindowsArg(bashCmd),
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                };
                using (Process proc = Process.Start(info))
                {
                    if (proc == null) return string.Empty;
                    string output = proc.StandardOutput.ReadLine() ?? string.Empty;
                    proc.WaitForExit(3000);
                    return proc.HasExited && proc.ExitCode == 0 ? output.Trim() : string.Empty;
                }
            }
            catch
            {
                return string.Empty;
            }
        }

        public static Dictionary<string, string> ReadConfigFlat(string repoRoot)
        {
            var dict = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            if (string.IsNullOrWhiteSpace(repoRoot)) return dict;
            string cfgPath = Path.Combine(repoRoot, "vrc2gtav.cfg");
            if (!File.Exists(cfgPath)) return dict;

            string currentSection = string.Empty;
            foreach (string rawLine in File.ReadAllLines(cfgPath, Encoding.UTF8))
            {
                string line = rawLine.Trim();
                if (line.Length == 0 || line.StartsWith("#") || line.StartsWith(";")) continue;
                if (line.StartsWith("[") && line.EndsWith("]"))
                {
                    currentSection = line.Substring(1, line.Length - 2).Trim();
                    continue;
                }
                int eqIdx = line.IndexOf('=');
                if (eqIdx <= 0) continue;
                string key = line.Substring(0, eqIdx).Trim();
                string val = line.Substring(eqIdx + 1).Trim();
                if (!string.IsNullOrEmpty(currentSection) && !string.IsNullOrEmpty(val))
                {
                    dict[currentSection + "." + key] = val;
                }
            }
            return dict;
        }

        public static bool SaveToConfig(string repoRoot, Vrc2GtavToolPaths paths, string cliLanguage, bool useWsl)
        {
            string effectiveRepo = useWsl ? repoRoot : SanitizePathForWindows(repoRoot);
            if (string.IsNullOrWhiteSpace(effectiveRepo) || !Directory.Exists(effectiveRepo)) return false;
            string cfgPath = Path.Combine(effectiveRepo, "vrc2gtav.cfg");
            string examplePath = Path.Combine(effectiveRepo, "vrc2gtav.cfg.example");
            if (!File.Exists(cfgPath) && File.Exists(examplePath))
            {
                File.Copy(examplePath, cfgPath, false);
            }

            List<string> lines = File.Exists(cfgPath)
                ? new List<string>(File.ReadAllLines(cfgPath, Encoding.UTF8))
                : new List<string>();

            string cfgUnityAssets = FormatCfgPath(paths.UnityAssets, useWsl);
            string cfgGtavRoot = FormatCfgPath(paths.GtavRoot, useWsl);
            string cfgBlender = FormatCfgPath(paths.BlenderExe, useWsl);
            string cfgRage = FormatCfgPath(paths.RageExe, useWsl);
            string cfgPython = FormatCfgPath(paths.PythonExe, useWsl);

            var dirUpdates = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
            {
                ["project_root"] = effectiveRepo.Replace('\\', '/'),
                ["unity_assets"] = cfgUnityAssets,
                ["gtav_root"] = cfgGtavRoot
            };
            string workRoot = Vrc2GtavConfigDiscovery.GetUnityWorkRootIfBundled(effectiveRepo);
            if (!string.IsNullOrEmpty(workRoot))
            {
                var existing = ReadConfigFlat(effectiveRepo);
                string cfgWork = FormatCfgPath(workRoot, useWsl);
                if (!string.IsNullOrEmpty(cfgWork))
                {
                    if (!existing.TryGetValue("directories.staging", out string st)
                        || string.IsNullOrEmpty(st)
                        || st.IndexOf("${project_root}", StringComparison.OrdinalIgnoreCase) >= 0
                        || st.IndexOf("/Assets/", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        dirUpdates["staging"] = cfgWork + "/staging";
                    }
                    if (!existing.TryGetValue("directories.backups", out string bk)
                        || string.IsNullOrEmpty(bk)
                        || bk.IndexOf("${project_root}", StringComparison.OrdinalIgnoreCase) >= 0
                        || bk.IndexOf("/Assets/", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        dirUpdates["backups"] = cfgWork + "/backups";
                    }
                }
            }

            var updates = new Dictionary<string, Dictionary<string, string>>(StringComparer.OrdinalIgnoreCase)
            {
                ["general"] = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                {
                    ["language"] = string.IsNullOrWhiteSpace(cliLanguage) ? "auto" : cliLanguage
                },
                ["directories"] = dirUpdates,
                ["executables"] = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                {
                    ["blender"] = cfgBlender,
                    ["rage"] = cfgRage,
                    ["python"] = cfgPython
                }
            };

            UpsertIniSections(lines, updates);
            File.WriteAllLines(cfgPath, lines, new UTF8Encoding(false));
            return true;
        }

        private static string FormatCfgPath(string value, bool useWsl)
        {
            if (string.IsNullOrWhiteSpace(value)) return string.Empty;
            string trimmed = value.Trim();
            if (!useWsl)
            {
                string win = SanitizePathForWindows(trimmed);
                return string.IsNullOrEmpty(win) ? string.Empty : win.Replace('\\', '/');
            }
            return IsLinuxStylePath(trimmed) ? trimmed : trimmed.Replace('\\', '/');
        }

        private static void UpsertIniSections(
            List<string> lines,
            Dictionary<string, Dictionary<string, string>> updates)
        {
            var pending = new Dictionary<string, Dictionary<string, string>>(StringComparer.OrdinalIgnoreCase);
            foreach (var sec in updates)
            {
                pending[sec.Key] = new Dictionary<string, string>(sec.Value, StringComparer.OrdinalIgnoreCase);
            }

            string currentSec = string.Empty;
            int lastContentLine = -1;
            for (int i = 0; i < lines.Count; i++)
            {
                string trimmed = lines[i].Trim();
                if (trimmed.StartsWith("[") && trimmed.EndsWith("]"))
                {
                    FlushPendingKeysForSection(lines, ref i, currentSec, lastContentLine, pending);
                    currentSec = trimmed.Substring(1, trimmed.Length - 2).Trim();
                    lastContentLine = i;
                    continue;
                }
                if (trimmed.Length > 0 && !trimmed.StartsWith("#") && !trimmed.StartsWith(";"))
                {
                    lastContentLine = i;
                }
                int eqIdx = trimmed.IndexOf('=');
                if (eqIdx <= 0 || trimmed.StartsWith("#") || trimmed.StartsWith(";")) continue;
                string key = trimmed.Substring(0, eqIdx).Trim();
                if (pending.TryGetValue(currentSec, out var secKeys) && secKeys.TryGetValue(key, out string newVal))
                {
                    lines[i] = key + " = " + newVal;
                    secKeys.Remove(key);
                }
            }

            int endIdx = lines.Count;
            FlushPendingKeysForSection(lines, ref endIdx, currentSec, lastContentLine, pending);

            foreach (var leftover in pending)
            {
                if (leftover.Value.Count == 0) continue;
                if (lines.Count > 0 && !string.IsNullOrWhiteSpace(lines[lines.Count - 1])) lines.Add(string.Empty);
                lines.Add("[" + leftover.Key + "]");
                foreach (var kv in leftover.Value)
                {
                    lines.Add(kv.Key + " = " + kv.Value);
                }
            }
        }

        private static void FlushPendingKeysForSection(
            List<string> lines,
            ref int cursorIndex,
            string sectionName,
            int lastContentLine,
            Dictionary<string, Dictionary<string, string>> pending)
        {
            if (string.IsNullOrEmpty(sectionName) || !pending.TryGetValue(sectionName, out var rem) || rem.Count == 0) return;
            int insertAt = lastContentLine >= 0 ? lastContentLine + 1 : cursorIndex;
            var toInsert = new List<string>();
            foreach (var kv in rem)
            {
                toInsert.Add(kv.Key + " = " + kv.Value);
            }
            lines.InsertRange(insertAt, toInsert);
            cursorIndex += toInsert.Count;
            rem.Clear();
        }

        /// <summary>
        /// Microsoft Store Python lives behind per-package aliases (`WindowsApps\PythonSoftwareFoundation.Python.3.12_*\python.exe`).
        /// The bare `WindowsApps\python.exe` is only a stub when Python is missing and opens the Store, so it is never run.
        /// </summary>
        internal static void AddStorePythons(List<string> targets, string windowsAppsDir)
        {
            if (!Directory.Exists(windowsAppsDir)) return;
            try
            {
                var packageDirs = new List<string>(Directory.GetDirectories(windowsAppsDir, "PythonSoftwareFoundation.Python.3*"));
                packageDirs.Sort((left, right) => StoreMinorVersion(right).CompareTo(StoreMinorVersion(left)));
                foreach (string dir in packageDirs) targets.Add(Path.Combine(dir, "python.exe"));
                if (!IsStoreStub(Path.Combine(windowsAppsDir, "python.exe"))) targets.Add(Path.Combine(windowsAppsDir, "python.exe"));
            }
            catch { }
        }

        private static int StoreMinorVersion(string packageDir)
        {
            string name = Path.GetFileName(packageDir) ?? string.Empty;
            int start = name.IndexOf("Python.3.", StringComparison.OrdinalIgnoreCase);
            if (start < 0) return 0;
            int cursor = start + "Python.3.".Length, minor = 0;
            while (cursor < name.Length && char.IsDigit(name[cursor])) minor = minor * 10 + (name[cursor++] - '0');
            return minor;
        }

        /// <summary>`WindowsApps\python.exe` is real only while a Store Python or the Python Install Manager package is installed.</summary>
        internal static bool IsStoreStub(string exePath)
        {
            string dir = (Path.GetDirectoryName(exePath) ?? string.Empty).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (!dir.EndsWith(Path.Combine("Microsoft", "WindowsApps"), StringComparison.OrdinalIgnoreCase)) return false;
            try { return Directory.GetDirectories(dir, "PythonSoftwareFoundation.Python*").Length == 0; }
            catch { return true; }
        }
    }

    [Serializable]
    internal sealed class Vrc2GtavSlotProfile
    {
        public bool ImportFaceBlendshapes = true;
        public bool ImportBodyBlendshapes = true;
        public bool EyeBlink = true;
        public float EyeBlinkStrength;
        public bool ForceBlink;
        public float MouthOpenStrength = 0.70f;
        // Idle jaw lock: until the user ticks the box, the pipeline decides per ped (on for the protagonists only)
        public bool DisableIdleMouthOpen = true;
        public bool IdleMouthChosen = false;
        public bool BloodDecals = true;
        public bool PhysBoneColliders = true;
        public bool OutlineHull;

        public string AvatarNameOverride = string.Empty;
        public int BlendshapesSourceIdx;
        public int PhysbonesSourceIdx;
        public string BlendshapesCfg = string.Empty;
        public string FaceBlendshapesAnim = string.Empty;
        public AnimationClip FaceAnimClip;
        public string PhysbonesCfg = string.Empty;
        public bool PhysbonesMarshmallow;
        public bool PhysbonesMarshmallowOff;  // forced off even when the avatar carries a Marshmallow PhysBone (wins over PhysbonesMarshmallow; neither set = automatic, follows the scene)
        public bool ForceReextract;

        public int AtlasResolutionIdx = 2;
        public int NormalResolutionIdx;
        public int SecondaryResolutionIdx;

        // VRChat Animator Playable Layers (Phase 2: auto-import from VRCAvatarDescriptor or manual override)
        public bool ExportAnimatorLayers = true;
        public bool BakeWithNdmf = true;
        public bool EnableFxLayer = true;
        public bool EnableGestureLayer = true;
        public bool EnableActionLayer = true;
        public bool EnableBaseLayer;
        public bool EnableAdditiveLayer = true;
        public RuntimeAnimatorController FxControllerObj;
        public string FxControllerPath = string.Empty;
        public RuntimeAnimatorController GestureControllerObj;
        public string GestureControllerPath = string.Empty;
        public RuntimeAnimatorController ActionControllerObj;
        public string ActionControllerPath = string.Empty;
        public RuntimeAnimatorController BaseControllerObj;
        public string BaseControllerPath = string.Empty;
        public RuntimeAnimatorController AdditiveControllerObj;
        public string AdditiveControllerPath = string.Empty;
        public UnityEngine.Object ExpressionsMenuObj;
        public string ExpressionsMenuPath = string.Empty;
        public UnityEngine.Object ExpressionParametersObj;
        public string ExpressionParametersPath = string.Empty;
        public bool AnimatorFoldout;
        public string AnimatorImportStatus = string.Empty;

        public void CopyFrom(Vrc2GtavSlotProfile src)
        {
            if (src == null) return;
            ImportFaceBlendshapes = src.ImportFaceBlendshapes;
            ImportBodyBlendshapes = src.ImportBodyBlendshapes;
            EyeBlink = src.EyeBlink;
            EyeBlinkStrength = src.EyeBlinkStrength;
            ForceBlink = src.ForceBlink;
            MouthOpenStrength = src.MouthOpenStrength;
            DisableIdleMouthOpen = src.DisableIdleMouthOpen;
            IdleMouthChosen = src.IdleMouthChosen;
            BloodDecals = src.BloodDecals;
            PhysBoneColliders = src.PhysBoneColliders;
            OutlineHull = src.OutlineHull;
            AvatarNameOverride = src.AvatarNameOverride ?? string.Empty;
            BlendshapesSourceIdx = src.BlendshapesSourceIdx;
            PhysbonesSourceIdx = src.PhysbonesSourceIdx;
            BlendshapesCfg = src.BlendshapesCfg ?? string.Empty;
            FaceBlendshapesAnim = src.FaceBlendshapesAnim ?? string.Empty;
            FaceAnimClip = src.FaceAnimClip;
            PhysbonesCfg = src.PhysbonesCfg ?? string.Empty;
            PhysbonesMarshmallow = src.PhysbonesMarshmallow;
            PhysbonesMarshmallowOff = src.PhysbonesMarshmallowOff;
            ForceReextract = src.ForceReextract;
            AtlasResolutionIdx = src.AtlasResolutionIdx;
            NormalResolutionIdx = src.NormalResolutionIdx;
            SecondaryResolutionIdx = src.SecondaryResolutionIdx;
            ExportAnimatorLayers = src.ExportAnimatorLayers;
            BakeWithNdmf = src.BakeWithNdmf;
            EnableFxLayer = src.EnableFxLayer;
            EnableGestureLayer = src.EnableGestureLayer;
            EnableActionLayer = src.EnableActionLayer;
            EnableBaseLayer = src.EnableBaseLayer;
            EnableAdditiveLayer = src.EnableAdditiveLayer;
            FxControllerObj = src.FxControllerObj;
            FxControllerPath = src.FxControllerPath ?? string.Empty;
            GestureControllerObj = src.GestureControllerObj;
            GestureControllerPath = src.GestureControllerPath ?? string.Empty;
            ActionControllerObj = src.ActionControllerObj;
            ActionControllerPath = src.ActionControllerPath ?? string.Empty;
            BaseControllerObj = src.BaseControllerObj;
            BaseControllerPath = src.BaseControllerPath ?? string.Empty;
            AdditiveControllerObj = src.AdditiveControllerObj;
            AdditiveControllerPath = src.AdditiveControllerPath ?? string.Empty;
            ExpressionsMenuObj = src.ExpressionsMenuObj;
            ExpressionsMenuPath = src.ExpressionsMenuPath ?? string.Empty;
            ExpressionParametersObj = src.ExpressionParametersObj;
            ExpressionParametersPath = src.ExpressionParametersPath ?? string.Empty;
            AnimatorImportStatus = src.AnimatorImportStatus ?? string.Empty;
        }

        public void SanitizePathsForWindows()
        {
            BlendshapesCfg = Vrc2GtavIniAndWsl.SanitizePathForWindows(BlendshapesCfg);
            FaceBlendshapesAnim = Vrc2GtavIniAndWsl.SanitizePathForWindows(FaceBlendshapesAnim);
            PhysbonesCfg = Vrc2GtavIniAndWsl.SanitizePathForWindows(PhysbonesCfg);
            FxControllerPath = Vrc2GtavIniAndWsl.SanitizePathForWindows(FxControllerPath);
            GestureControllerPath = Vrc2GtavIniAndWsl.SanitizePathForWindows(GestureControllerPath);
            ActionControllerPath = Vrc2GtavIniAndWsl.SanitizePathForWindows(ActionControllerPath);
            BaseControllerPath = Vrc2GtavIniAndWsl.SanitizePathForWindows(BaseControllerPath);
            AdditiveControllerPath = Vrc2GtavIniAndWsl.SanitizePathForWindows(AdditiveControllerPath);
            ExpressionsMenuPath = Vrc2GtavIniAndWsl.SanitizePathForWindows(ExpressionsMenuPath);
            ExpressionParametersPath = Vrc2GtavIniAndWsl.SanitizePathForWindows(ExpressionParametersPath);
        }
    }
}
