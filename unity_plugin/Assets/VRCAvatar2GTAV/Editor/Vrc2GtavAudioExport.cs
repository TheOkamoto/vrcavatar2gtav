using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using UnityEngine.Networking;

namespace Vrc2Gtav.Editor
{
    /// <summary>One AudioSource of the (NDMF-processed) avatar, as the GTA V runtime needs it.</summary>
    [Serializable]
    internal sealed class Vrc2GtavAudioSourceInfo
    {
        public string path = string.Empty;          // GameObject path relative to the avatar root (same convention as animation curves)
        public string wav = string.Empty;           // PCM16 WAV written next to the bake JSON
        public float volume = 1f;
        public float pitch = 1f;
        public float spatial_blend;
        public float min_distance = 1f;
        public float max_distance = 500f;
        public bool loop;
        public bool play_on_awake = true;
        public bool component_enabled = true;
        public bool mute;
        public string[] chain_paths = new string[0];   // self and every ancestor up to (not including) the avatar root
        public bool[] chain_active = new bool[0];      // activeSelf of each, in the same order
    }

    /// <summary>An AudioClip asset referenced by an animator behaviour (VRCAnimatorPlayAudio), converted to WAV.</summary>
    [Serializable]
    internal sealed class Vrc2GtavAudioFileInfo
    {
        public string asset_path = string.Empty;
        public string wav = string.Empty;
    }

    /// <summary>
    /// Generic audio export: every AudioSource that exists on the avatar after NDMF ran (whichever plugin or prefab put it there)
    /// plus every AudioClip played by VRCAnimatorPlayAudio behaviours. Unity decodes any format (ogg, mp3, wav...), so the clips
    /// are handed to the game as plain PCM16 WAV files that the ASI can mix without a codec.
    /// </summary>
    internal static class Vrc2GtavAudioExport
    {
        public static void Collect(GameObject clone, string outDir, out Vrc2GtavAudioSourceInfo[] sources, out Vrc2GtavAudioFileInfo[] files)
        {
            var sourceRows = new List<Vrc2GtavAudioSourceInfo>();
            var fileRows = new List<Vrc2GtavAudioFileInfo>();
            var wavByClip = new Dictionary<AudioClip, string>();
            string audioDir = Path.Combine(outDir, "audio");
            foreach (AudioSource audio in clone.GetComponentsInChildren<AudioSource>(true))
            {
                if (audio == null || audio.clip == null) continue;
                string wav = ConvertClip(audio.clip, audioDir, wavByClip);
                if (string.IsNullOrEmpty(wav)) continue;
                var paths = new List<string>();
                var actives = new List<bool>();
                for (Transform node = audio.transform; node != null && node != clone.transform; node = node.parent)
                {
                    paths.Add(PathOf(node, clone.transform));
                    actives.Add(node.gameObject.activeSelf);
                }
                sourceRows.Add(new Vrc2GtavAudioSourceInfo
                {
                    path = PathOf(audio.transform, clone.transform),
                    wav = wav,
                    volume = audio.volume,
                    pitch = audio.pitch,
                    spatial_blend = audio.spatialBlend,
                    min_distance = audio.minDistance,
                    max_distance = audio.maxDistance,
                    loop = audio.loop,
                    play_on_awake = audio.playOnAwake,
                    component_enabled = audio.enabled,
                    mute = audio.mute,
                    chain_paths = paths.ToArray(),
                    chain_active = actives.ToArray(),
                });
            }
            foreach (AudioClip clip in CollectBehaviourClips(clone))
            {
                string wav = ConvertClip(clip, audioDir, wavByClip);
                string assetPath = AssetDatabase.GetAssetPath(clip);
                if (string.IsNullOrEmpty(wav) || string.IsNullOrEmpty(assetPath)) continue;
                fileRows.Add(new Vrc2GtavAudioFileInfo { asset_path = assetPath, wav = wav });
            }
            sources = sourceRows.ToArray();
            files = fileRows.ToArray();
        }

        private static string PathOf(Transform node, Transform root)
        {
            var parts = new List<string>();
            for (; node != null && node != root; node = node.parent) parts.Add(node.name);
            parts.Reverse();
            return string.Join("/", parts.ToArray());
        }

        /// <summary>AudioClips named by the `Clips` array of every VRCAnimatorPlayAudio behaviour in the avatar's playable layers.</summary>
        private static IEnumerable<AudioClip> CollectBehaviourClips(GameObject clone)
        {
            var found = new HashSet<AudioClip>();
            var seen = new HashSet<RuntimeAnimatorController>();
            foreach (Component comp in clone.GetComponentsInChildren<Component>(true))
            {
                if (comp == null || comp.GetType().Name != "VRCAvatarDescriptor") continue;
                using (var so = new SerializedObject(comp))
                {
                    SerializedProperty layers = so.FindProperty("baseAnimationLayers");
                    for (int i = 0; layers != null && layers.isArray && i < layers.arraySize; i++)
                    {
                        SerializedProperty ctrlProp = layers.GetArrayElementAtIndex(i).FindPropertyRelative("animatorController");
                        var ctrl = ctrlProp != null ? ctrlProp.objectReferenceValue as AnimatorController : null;
                        if (ctrl == null || !seen.Add(ctrl)) continue;
                        foreach (AnimatorControllerLayer layer in ctrl.layers) ScanMachine(layer.stateMachine, found);
                    }
                }
            }
            return found;
        }

        private static void ScanMachine(AnimatorStateMachine machine, HashSet<AudioClip> found)
        {
            if (machine == null) return;
            ScanBehaviours(machine.behaviours, found);
            foreach (ChildAnimatorState child in machine.states)
                if (child.state != null) ScanBehaviours(child.state.behaviours, found);
            foreach (ChildAnimatorStateMachine sub in machine.stateMachines) ScanMachine(sub.stateMachine, found);
        }

        private static void ScanBehaviours(StateMachineBehaviour[] behaviours, HashSet<AudioClip> found)
        {
            foreach (StateMachineBehaviour behaviour in behaviours)
            {
                if (behaviour == null || behaviour.GetType().Name != "VRCAnimatorPlayAudio") continue;
                using (var so = new SerializedObject(behaviour))
                {
                    SerializedProperty clips = so.FindProperty("Clips");
                    for (int i = 0; clips != null && clips.isArray && i < clips.arraySize; i++)
                    {
                        var clip = clips.GetArrayElementAtIndex(i).objectReferenceValue as AudioClip;
                        if (clip != null) found.Add(clip);
                    }
                }
            }
        }

        private static string ConvertClip(AudioClip clip, string audioDir, Dictionary<AudioClip, string> cache)
        {
            string cached;
            if (cache.TryGetValue(clip, out cached)) return cached;
            string result = string.Empty;
            try
            {
                string assetPath = AssetDatabase.GetAssetPath(clip);
                string guid = string.IsNullOrEmpty(assetPath) ? clip.GetInstanceID().ToString() : AssetDatabase.AssetPathToGUID(assetPath);
                Directory.CreateDirectory(audioDir);
                string target = Path.Combine(audioDir, guid + ".wav");
                if (WritePcm16Wav(clip, target)) result = target;
                else Debug.LogWarning("[Vrc2Gtav] Audio clip could not be decoded, skipped: " + clip.name);
            }
            catch (Exception ex)
            {
                Debug.LogWarning("[Vrc2Gtav] Audio clip export failed (" + clip.name + "): " + ex.Message);
            }
            cache[clip] = result;
            return result;
        }

        /// <summary>
        /// Samples of a clip. AudioClip.GetData needs the clip fully loaded, which Unity finishes on later frames (never inside one
        /// export call), so the source file is also decoded through UnityWebRequest with a busy wait: that path loads synchronously.
        /// </summary>
        private static bool TryGetSamples(AudioClip clip, out float[] data, out AudioClip decoded)
        {
            decoded = null;
            data = new float[clip.samples * clip.channels];
            clip.LoadAudioData();
            if (clip.GetData(data, 0)) return true;
            string assetPath = AssetDatabase.GetAssetPath(clip);
            if (string.IsNullOrEmpty(assetPath) || !File.Exists(assetPath)) return false;
            string ext = Path.GetExtension(assetPath).ToLowerInvariant();
            AudioType type = ext == ".ogg" ? AudioType.OGGVORBIS : ext == ".mp3" ? AudioType.MPEG : ext == ".wav" ? AudioType.WAV : AudioType.UNKNOWN;
            if (type == AudioType.UNKNOWN) return false;
            using (UnityWebRequest request = UnityWebRequestMultimedia.GetAudioClip(new Uri(Path.GetFullPath(assetPath)).AbsoluteUri, type))
            {
                ((DownloadHandlerAudioClip)request.downloadHandler).streamAudio = false;
                UnityWebRequestAsyncOperation op = request.SendWebRequest();
                for (int wait = 0; !op.isDone && wait < 3000; wait++) System.Threading.Thread.Sleep(10);
                if (!op.isDone || request.result != UnityWebRequest.Result.Success) return false;
                decoded = DownloadHandlerAudioClip.GetContent(request);
            }
            if (decoded == null) return false;
            for (int wait = 0; wait < 300 && decoded.loadState == AudioDataLoadState.Loading; wait++) System.Threading.Thread.Sleep(10);
            data = new float[decoded.samples * decoded.channels];
            return decoded.GetData(data, 0);
        }

        private static bool WritePcm16Wav(AudioClip clip, string file)
        {
            if (clip.samples <= 0 || clip.channels <= 0) return false;
            float[] data;
            AudioClip decoded;
            bool got = TryGetSamples(clip, out data, out decoded);
            int channels = decoded != null ? decoded.channels : clip.channels;
            int frequency = decoded != null ? decoded.frequency : clip.frequency;
            if (decoded != null) UnityEngine.Object.DestroyImmediate(decoded);
            if (!got)
            {
                Debug.LogWarning("[Vrc2Gtav] AudioClip could not be read: '" + clip.name + "' (load state " + clip.loadState + ", samples " + clip.samples + ")");
                return false;
            }
            using (var stream = new FileStream(file, FileMode.Create, FileAccess.Write))
            using (var writer = new BinaryWriter(stream))
            {
                int byteCount = data.Length * 2;
                writer.Write(new[] { 'R', 'I', 'F', 'F' });
                writer.Write(36 + byteCount);
                writer.Write(new[] { 'W', 'A', 'V', 'E', 'f', 'm', 't', ' ' });
                writer.Write(16);
                writer.Write((short)1);
                writer.Write((short)channels);
                writer.Write(frequency);
                writer.Write(frequency * channels * 2);
                writer.Write((short)(channels * 2));
                writer.Write((short)16);
                writer.Write(new[] { 'd', 'a', 't', 'a' });
                writer.Write(byteCount);
                foreach (float sample in data)
                    writer.Write((short)Mathf.Clamp(Mathf.RoundToInt(sample * 32767f), -32768, 32767));
            }
            return true;
        }
    }
}
