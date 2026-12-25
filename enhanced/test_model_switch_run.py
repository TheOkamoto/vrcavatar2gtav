"""The test ASI runs the character at the airport the way the Legacy autotest does (move = run, follow = 1, azimuth), for the cloth."""

from pathlib import Path
import configparser
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
SWITCH = (REPO / "enhanced" / "asi" / "enhanced_model_switch.cpp").read_text(encoding="utf-8")
RUN_INI = REPO / "enhanced" / "asi" / "EnhancedModelSwitch_corrida.ini"
LEGACY = (REPO / "scripts" / "vtoon_asi" / "u2r" / "u2r_animator_autotest.hpp").read_text(encoding="utf-8")
LEGACY_RUN_INI = REPO.parent / "tools" / "handoff" / "aero_com.ini"
HARNESS = (REPO.parent / "tools" / "handoff" / "enhanced" / "testar_asi.ps1")

NATIVES = {
    "GoStraightToCoord": "kGoStraightToCoord",
    "ClearPedTasks": "kClearTasks",
    "AttachCamToEntity": "kAttachCamToEntity",
    "PointCamAtEntity": "kPointCamAtEntity",
}


def squeeze(text):
    return re.sub(r"\s+", " ", text)


def read_ini(path):
    parser = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    parser.optionxform = str
    parser.read(path, encoding="utf-8")
    return parser


class RunNativesTest(unittest.TestCase):
    def test_every_running_native_has_the_hash_the_legacy_autotest_uses(self):
        for enhanced_name, legacy_name in NATIVES.items():
            enhanced = re.search(rf"\b{enhanced_name}\s*=\s*0x([0-9A-Fa-f]{{16}})ull", SWITCH)
            legacy = re.search(rf"\b{legacy_name}\s*=\s*0x([0-9A-Fa-f]{{16}})ull", LEGACY)
            self.assertIsNotNone(enhanced, enhanced_name)
            self.assertIsNotNone(legacy, legacy_name)
            self.assertEqual(enhanced.group(1).upper(), legacy.group(1).upper(), enhanced_name)


class RunBehaviourTest(unittest.TestCase):
    def test_run_goes_150_metres_straight_ahead_at_the_gait_of_the_legacy(self):
        text = squeeze(SWITCH)
        for fragment in ("!_wcsnicmp(move, L\"walk\", 4) ? 1", "!_wcsnicmp(move, L\"run\", 3) ? 2", "!_wcsnicmp(move, L\"sprint\", 6) ? 3",
                         "rootX - std::sin(headingRadians) * 150.0f", "rootY + std::cos(headingRadians) * 150.0f",
                         "static_cast<float>(shot.gait), -1, shot.heading, 0.5f"):
            self.assertIn(fragment, text)
        self.assertIn("fromPos.posX - std::sin(headRad) * 150.0f", squeeze(LEGACY))  # the Legacy sends it to the same point

    def test_running_ped_is_not_frozen_and_stops_when_the_shot_ends(self):
        text = squeeze(SWITCH)
        self.assertIn("if (!shot.gait) Call(Native::FreezePosition, ped, true);", text)
        self.assertIn("if (shot.gait) Call(Native::ClearPedTasks, ped);", text)

    def test_camera_follows_the_ped_around_the_ped_like_the_legacy(self):
        text = squeeze(SWITCH)
        self.assertIn("Call(Native::AttachCamToEntity, cam, ped, std::sin(around) * dist, std::cos(around) * dist, 0.19f + (aimZ - rootZ), true);", text)
        self.assertIn("Call(Native::PointCamAtEntity, cam, ped, 0.0f, 0.0f, 0.05f + (aimZ - rootZ), true);", text)
        self.assertIn("kAttachCamToEntity, camHandle_, pedHandle, std::sin(aziRad) * camDist, std::cos(aziRad) * camDist", squeeze(LEGACY))

    def test_wait_time_of_each_shot_replaces_the_hold_of_the_scene(self):
        self.assertIn("(shot.holdMs > 0 ? static_cast<ULONGLONG>(shot.holdMs) : static_cast<ULONGLONG>(hold))", squeeze(SWITCH))


class HuntersTest(unittest.TestCase):
    """Martin Madrazo's men hunt the player of this save (the Legacy test save is another one): the red dots of the map ruin the frames."""

    def test_peds_of_the_world_are_listed_and_the_ones_that_dislike_or_hate_the_player_are_deleted(self):
        text = squeeze(SWITCH)
        self.assertIn('bind(worldGetAllPeds, "?worldGetAllPeds@@YAHPEAHH@Z", "worldGetAllPeds");', text)
        self.assertIn("shv.worldGetAllPeds(peds, 256)", text)
        self.assertIn("Call(Native::RelationshipBetweenPeds, handle, player);", text)
        self.assertIn("if (feeling != 4 && feeling != 5) continue;", text)  # 4 dislike, 5 hate: the others (respect, like, neutral) stay
        self.assertIn("Call(Native::SetAsMissionEntity, handle, true, true);", text)
        self.assertIn("Call(Native::DeletePed, &handle);", text)
        self.assertIn("next = GetTickCount64() + 500;", text)

    def test_their_car_is_deleted_with_them_but_never_the_car_of_the_player(self):
        text = squeeze(SWITCH)
        self.assertIn("Call(Native::VehiclePedIsIn, handle, true);", text)  # true: the last vehicle too, for a ped that already got out
        self.assertIn("const bool car = vehicle && vehicle != playerVehicle;", text)
        self.assertIn("Call(Native::DeleteVehicle, &vehicle);", text)
        self.assertLess(text.index("Call(Native::DeleteVehicle, &vehicle);"), text.index("Call(Native::DeletePed, &handle);"))

    def test_the_player_is_never_deleted_and_the_world_is_not_cleared(self):
        text = squeeze(SWITCH)
        self.assertIn("if (!handle || handle == player) continue;", text)
        self.assertNotIn("ClearAreaOfPeds", text)  # the area clearing did not reach the story peds and emptied the airport of ordinary pedestrians

    def test_delete_ped_has_the_hash_of_the_legacy_autotest(self):
        enhanced = re.search(r"\bDeletePed\s*=\s*0x([0-9A-Fa-f]{16})ull", SWITCH)
        legacy = re.search(r"\bkDeletePed\s*=\s*0x([0-9A-Fa-f]{16})ull",
                           (REPO / "scripts" / "vtoon_asi" / "u2r" / "u2r_autotest_actors.hpp").read_text(encoding="utf-8"))
        self.assertEqual(enhanced.group(1).upper(), legacy.group(1).upper())

    def test_the_removal_is_part_of_the_police_off_of_every_frame_of_every_wait(self):
        text = squeeze(SWITCH)
        self.assertRegex(text, r"void PoliceOff\(\) \{ ClearHunters\(\);")
        self.assertIn("PoliceOff(); DrawLabel(); shv.scriptWait(0);", text)


class RunIniTest(unittest.TestCase):
    def test_four_shots_of_each_character_at_the_airport_like_the_legacy_ini(self):
        ini = read_ini(RUN_INI)
        self.assertEqual(ini["scene"]["hour"], "13")
        self.assertEqual(ini["shot1"]["place"], "-1348.00, -3044.00, 13.94, 180")
        self.assertEqual([ini[f"shot{number}"].get("move", "") for number in (1, 2, 3, 4)], ["", "run", "run", ""])
        self.assertEqual([ini[f"shot{number}"].get("follow", "0") for number in (1, 2, 3, 4)], ["0", "1", "1", "1"])
        self.assertEqual([ini[f"shot{number}"].get("azimuth", "0") for number in (1, 2, 3, 4)], ["0", "90", "180", "180"])
        self.assertEqual({ini[f"shot{number}"]["place"] for number in (1, 2, 3, 4)}, {"-1348.00, -3044.00, 13.94, 180"})

    def test_place_and_angles_are_the_ones_of_the_legacy_airport_ini(self):
        if not LEGACY_RUN_INI.exists():
            self.skipTest("the Legacy handoff ini is outside the repository on this machine")
        legacy = read_ini(LEGACY_RUN_INI)
        mine = read_ini(RUN_INI)
        self.assertEqual(mine["shot1"]["place"], legacy["Shot1"]["place"].strip())
        self.assertEqual(mine["shot2"]["azimuth"], legacy["Shot2"]["azimuth"].strip())
        self.assertEqual(mine["shot3"]["azimuth"], legacy["Shot3"]["azimuth"].strip())
        self.assertEqual(mine["scene"]["hour"], legacy["Run"]["hour"].strip())

    def test_all_six_avatars_run_in_one_session(self):
        names = [name.strip() for name in read_ini(RUN_INI)["switch"]["models"].split(",")]
        self.assertEqual(names, ["player_zero", "player_one", "player_two", "ig_denise", "ig_amandatownley", "ig_davenorton"])

    def test_harness_takes_the_scenario_ini_by_name(self):
        if not HARNESS.exists():
            self.skipTest("the harness is outside the repository on this machine")
        text = HARNESS.read_text(encoding="utf-8-sig")
        self.assertIn("[string]$IniModelo = 'EnhancedModelSwitch.ini'", text)
        self.assertEqual(text.count("\\repo\\enhanced\\asi\\$IniModelo"), 2)


if __name__ == "__main__":
    unittest.main()
