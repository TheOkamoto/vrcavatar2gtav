using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    /// <summary>One story character: its tab label and every model the game uses for it (gameplay and cutscene).</summary>
    internal sealed class StoryNpc
    {
        public readonly string Label;
        public readonly string[] Models;

        public StoryNpc(string label, params string[] models)
        {
            Label = label;
            Models = models;
        }

        /// <summary>Model that identifies the character's slot.</summary>
        public string Key => Models[0];
    }

    /// <summary>
    /// Characters of the main story that can receive an avatar. Model names were checked against the game archives.
    /// </summary>
    internal static class Vrc2GtavStoryNpcs
    {
        /// <summary>GTAVVToon.asi has one shader profile per character left after the three protagonists.</summary>
        public const int MaxSelected = 12;

        private const string FoldoutKey = "Vrc2Gtav.StoryNpcFoldout";

        public static readonly StoryNpc[] Catalog =
        {
            new StoryNpc("Lamar Davis", "ig_lamardavis", "cs_lamardavis"),
            new StoryNpc("Amanda De Santa", "ig_amandatownley", "cs_amandatownley"),
            new StoryNpc("Tracey De Santa", "ig_tracydisanto", "cs_tracydisanto"),
            new StoryNpc("Jimmy De Santa", "ig_jimmydisanto", "cs_jimmydisanto"),
            new StoryNpc("Lester Crest", "ig_lestercrest", "cs_lestercrest"),
            new StoryNpc("Ron Jakowski", "ig_nervousron", "cs_nervousron"),
            new StoryNpc("Wade Hebert", "ig_wade", "cs_wade"),
            new StoryNpc("Chef", "ig_chef", "csb_chef"),
            new StoryNpc("Dave Norton", "ig_davenorton", "cs_davenorton"),
            new StoryNpc("Steve Haines", "ig_stevehains", "cs_stevehains"),
            new StoryNpc("Devin Weston", "ig_devin", "cs_devin"),
            new StoryNpc("Solomon Richards", "ig_solomon", "cs_solomon"),
            new StoryNpc("Denise Clinton", "ig_denise", "cs_denise"),
            new StoryNpc("Tanisha Jackson", "ig_tanisha", "cs_tanisha"),
            new StoryNpc("Stretch", "ig_stretch", "cs_stretch"),
            new StoryNpc("Simeon Yetarian", "ig_siemonyetarian", "cs_siemonyetarian"),
            new StoryNpc("Martin Madrazo", "cs_martinmadrazo"),
            new StoryNpc("Patricia Madrazo", "ig_patricia", "cs_patricia"),
            new StoryNpc("Floyd Hebert", "ig_floyd", "cs_floyd"),
            new StoryNpc("Molly Schultz", "ig_molly", "cs_molly"),
            new StoryNpc("Dr. Friedlander", "ig_drfriedlander", "cs_drfriedlander"),
            new StoryNpc("Wei Cheng", "ig_chengsr", "cs_chengsr"),
            new StoryNpc("Tao Cheng", "ig_taocheng", "cs_taocheng"),
            new StoryNpc("Paige Harris", "ig_paige", "csb_paige")
        };

        public static StoryNpc Find(string key)
        {
            for (int i = 0; i < Catalog.Length; i++)
            {
                if (Catalog[i].Key == key) return Catalog[i];
            }
            return null;
        }

        /// <summary>True for a gameplay or cutscene model of a story character (never for a protagonist).</summary>
        public static bool IsStoryModel(string model)
        {
            for (int i = 0; i < Catalog.Length; i++)
            {
                if (System.Array.IndexOf(Catalog[i].Models, model) >= 0) return true;
            }
            return false;
        }

        /// <summary>Models a slot builds: both of a story character, or the protagonist itself.</summary>
        public static string[] ModelsFor(string pedModel)
        {
            StoryNpc npc = Find(pedModel);
            return npc != null ? npc.Models : new[] { pedModel };
        }

        /// <summary>A hidden slot per character; it gets a tab once the character is marked.</summary>
        public static void AddSlots(List<ProtagonistAvatarSlot> slots)
        {
            for (int i = 0; i < Catalog.Length; i++)
            {
                slots.Add(new ProtagonistAvatarSlot { PedModel = Catalog[i].Key, LabelKey = Catalog[i].Label, ShortLabelKey = Catalog[i].Label });
            }
        }

        /// <summary>Checklist under the protagonists. Returns the key of a character marked just now, else null.</summary>
        public static string DrawPicker(UiLanguageMode lang, Vrc2GtavExportOptions opts, GUIStyle hintStyle)
        {
            string added = null;
            string title = Vrc2GtavLocalization.Get(lang, "npc.section") + " (" + opts.StoryNpcs.Count + ")";
            bool open = EditorGUILayout.Foldout(SessionState.GetBool(FoldoutKey, opts.StoryNpcs.Count > 0), title, true);
            SessionState.SetBool(FoldoutKey, open);
            if (!open) return null;

            GUILayout.Label(Vrc2GtavLocalization.Get(lang, "npc.hint"), hintStyle);
            for (int i = 0; i < Catalog.Length; i++)
            {
                StoryNpc npc = Catalog[i];
                bool marked = opts.StoryNpcs.Contains(npc.Key);
                bool full = !marked && opts.StoryNpcs.Count >= MaxSelected;
                using (new EditorGUI.DisabledScope(full))
                {
                    bool next = EditorGUILayout.ToggleLeft(new GUIContent(npc.Label, string.Join(", ", npc.Models)), marked);
                    if (next == marked) continue;
                    if (next)
                    {
                        opts.StoryNpcs.Add(npc.Key);
                        added = npc.Key;
                    }
                    else opts.StoryNpcs.Remove(npc.Key);
                }
            }
            return added;
        }
    }
}
