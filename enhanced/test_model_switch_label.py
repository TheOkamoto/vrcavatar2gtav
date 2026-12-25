"""The test ASI writes which model and which photo is on screen, top left, like the Legacy autotest does."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
SWITCH = (REPO / "enhanced" / "asi" / "enhanced_model_switch.cpp").read_text(encoding="utf-8")
SWITCH_INI = (REPO / "enhanced" / "asi" / "EnhancedModelSwitch.ini").read_text(encoding="utf-8")
LEGACY = (REPO / "scripts" / "vtoon_asi" / "u2r" / "u2r_animator_autotest.hpp").read_text(encoding="utf-8")

# the seven calls of the label: Enhanced enum name -> Legacy constant name
LABEL_NATIVES = {
    "SetTextFont": "kSetTextFont",
    "SetTextScale": "kSetTextScale",
    "SetTextColour": "kSetTextColour",
    "SetTextOutline": "kSetTextOutline",
    "BeginTextDisplay": "kBeginTextDisplay",
    "AddTextPlayerName": "kAddTextPlayerName",
    "EndTextDisplay": "kEndTextDisplay",
}


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class NativeHashTest(unittest.TestCase):
    def test_every_label_native_has_the_hash_the_legacy_autotest_uses(self):
        for enhanced_name, legacy_name in LABEL_NATIVES.items():
            enhanced = re.search(rf"\b{enhanced_name}\s*=\s*0x([0-9A-Fa-f]{{16}})ull", SWITCH)
            legacy = re.search(rf"\b{legacy_name}\s*=\s*0x([0-9A-Fa-f]{{16}})ull", LEGACY)
            self.assertIsNotNone(enhanced, enhanced_name)
            self.assertIsNotNone(legacy, legacy_name)
            self.assertEqual(enhanced.group(1).upper(), legacy.group(1).upper(), enhanced_name)


class LabelTest(unittest.TestCase):
    def test_label_is_drawn_with_the_legacy_style_every_frame_of_every_wait(self):
        text = squeeze(SWITCH)
        self.assertIn("PoliceOff(); DrawLabel(); shv.scriptWait(0);", text)
        for fragment in ("Call(Native::SetTextFont, 0);", "Call(Native::SetTextScale, 0.0f, 0.45f);", "Call(Native::SetTextColour, 255, 235, 90, 255);",
                         "Call(Native::SetTextOutline);", 'Call(Native::BeginTextDisplay, "STRING");', "Call(Native::AddTextPlayerName, shotLabel);",
                         "Call(Native::EndTextDisplay, 0.012f, 0.19f, 0);"):
            self.assertIn(fragment, text)

    def test_text_says_model_protagonist_photo_and_frame(self):
        text = squeeze(SWITCH)
        self.assertIn('"modelo %d/%d %s%s foto %d/%d %s"', text)  # squeeze() turns the double spaces of the label into one
        for protagonist in ('return " (Michael)";', 'return " (Franklin)";', 'return " (Trevor)";'):
            self.assertIn(protagonist, text)
        self.assertIn('!_stricmp(name, "player_zero")', text)  # the model names are case-insensitive, so is the character note
        self.assertIn('shot.distant ? "longe" : shot.gait ? (shot.gait == 1 ? "andando" : "correndo") : shot.face ? "rosto" : "corpo"', text)

    def test_label_stays_in_static_storage_and_goes_away_after_the_photos(self):
        text = squeeze(SWITCH)
        self.assertIn("char shotLabel[128] = {};", text)  # the native keeps the pointer until the frame is drawn
        self.assertIn("shotLabel[0] = 0;", text)
        self.assertIn("SetModelForLabel(index + 1, count, names[index]);", text)

    def test_text_is_plain_ascii_the_native_font_can_draw(self):
        for line in SWITCH.splitlines():
            if "modelo %d" in line:
                self.assertTrue(line.isascii(), line)


class ShippedIniTest(unittest.TestCase):
    def test_default_models_are_the_six_avatars_with_the_mafuyu_as_dave(self):
        line = re.search(r"(?m)^models=(.*)$", SWITCH_INI).group(1).strip()
        models = line.replace(" ", "").split(",")
        self.assertEqual(models, ["player_zero", "player_one", "player_two", "ig_denise", "ig_amandatownley", "ig_davenorton"])
        self.assertNotIn(";", line)  # ReadValue refuses a value whose RAW length (comment included) reaches 255 characters: no comment on this line


if __name__ == "__main__":
    unittest.main()
