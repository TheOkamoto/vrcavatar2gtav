"""Contract of Vrc2GtavMarshmallowInit.cs (it has no runnable test: it needs Unity and the Marshmallow PB asset). The audits of 29/12/2026 (Opus, agy) found in it: a collider
compared as `object` (a lost or destroyed one is "fake null" for Unity), the version stamped before steps that can throw, no prefab override record, the generic
TargetInvocationException message and a header that said the avatar of the user is never touched. The compile is checked by tools/handoff/unity_csc_check.py (error CS: 0)."""

import re
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parent.parent / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor" / "Vrc2GtavMarshmallowInit.cs").read_text(encoding="utf-8-sig")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class MarshmallowInitContractTest(unittest.TestCase):
    def test_a_collider_is_compared_as_a_unity_object(self):
        text = squeeze(SOURCE)
        self.assertIn("(colliders.GetValue(slot) as UnityEngine.Object) != null", text)
        self.assertNotIn("colliders.GetValue(slot) != null", text)

    def test_a_failed_step_restores_the_version_and_tells_the_real_error(self):
        text = squeeze(SOURCE)
        self.assertIn('string versionBefore = componentType.GetField("_version")?.GetValue(component) as string;', text)
        catch = text[text.index("catch (Exception error)"):]
        self.assertLess(catch.index('componentType.GetField("_version")?.SetValue(component, versionBefore);'), catch.index("(error.InnerException ?? error).Message"))
        self.assertIn("if (markDirty) MarkChanged(component);", catch)  # what was filled is still recorded for the avatar of the user

    def test_the_avatar_of_the_user_gets_the_prefab_override_and_the_scene_mark(self):
        mark = squeeze(SOURCE[SOURCE.index("private static void MarkChanged("):SOURCE.index("private static bool InitializeOne(")])
        self.assertIn("EditorUtility.SetDirty(component);", mark)
        self.assertIn("if (PrefabUtility.IsPartOfPrefabInstance(component)) PrefabUtility.RecordPrefabInstancePropertyModifications(component);", mark)
        self.assertIn("EditorSceneManager.MarkSceneDirty(component.gameObject.scene)", mark)

    def test_the_editor_field_is_found_whatever_its_visibility_and_a_preset_that_did_not_appear_is_not_a_change(self):
        text = squeeze(SOURCE)
        self.assertIn('editorType.GetField("marshmallow", AnyMember)?.SetValue(editor, component);', text)
        self.assertIn("if (PresetAt(presetsField, indexField, component) != null) changed = true;", text)

    def test_the_header_does_not_say_the_avatar_of_the_user_is_never_touched(self):
        head = SOURCE[:SOURCE.index("using System;")]
        self.assertNotIn("is never touched", head)
        self.assertIn("It is never reset behind the user's back", head)


    def test_a_fresh_component_with_no_preset_goes_back_to_its_version(self):
        # audit of 29/12/2026 (agy): the version was stamped "2.0" before the presets, and a component without a preset stayed stamped (and was never initialised again)
        text = squeeze(SOURCE)
        self.assertIn("stampedFresh = freshComponent;", text)
        body = text[text.index("if (preset == null) {"):]
        self.assertLess(body.index("if (stampedFresh) { version.SetValue(component, savedVersion); changed = avatarSet; }"), body.index("return changed;"))


if __name__ == "__main__":
    unittest.main()
