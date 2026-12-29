"""Sheer garments that lie on top of each other are baked from the lowest Unity render queue up (the belly of the Danzai Bunny, 29/12/2026): the bunny suit (4000) over the
mesh tights (3000) must see the tights already baked, not the skin under them."""

from pathlib import Path
import sys
import unittest

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "scripts" / "common_tools"
sys.path.insert(0, str(TOOLS))
import blender_sheer_garment_layer as sheer  # noqa: E402

HELPER = (TOOLS / "blender_hair_helper.py").read_text(encoding="utf-8")
LAYER = (TOOLS / "blender_sheer_garment_layer.py").read_text(encoding="utf-8")


class Recorder:
    """Stands in for the bake of one group: remembers what it was asked and says which slots it baked."""

    def __init__(self, baked_by_group=None):
        self.calls = []
        self.shared = []
        self.baked_by_group = baked_by_group or {}

    def __call__(self, mesh_obj, atlas_image, group, unbaked, shared=None):
        self.calls.append((list(group), set(unbaked)))
        self.shared.append(shared)
        baked = self.baked_by_group.get(tuple(group), set(group))
        return 10 * len(baked), set(baked)


class BakeOrderTest(unittest.TestCase):
    def setUp(self):
        self.original = sheer._bake_group

    def tearDown(self):
        sheer._bake_group = self.original

    def run_bake(self, slots, queues, baked_by_group=None):
        recorder = Recorder(baked_by_group)
        self.recorder = recorder
        sheer._bake_group = recorder
        result = sheer.bake_see_through(object(), object(), slots, slot_queues=queues)
        return recorder.calls, result

    def test_without_queues_all_slots_are_one_group(self):
        calls, result = self.run_bake([16, 12, 29], None)
        self.assertEqual(calls, [([12, 16, 29], {12, 16, 29})])
        self.assertEqual(result, (30, {12, 16, 29}))

    def test_one_queue_for_all_is_one_group(self):
        calls, _result = self.run_bake([12, 16], {12: 3000, 16: 3000})
        self.assertEqual(len(calls), 1)

    def test_the_lower_queue_is_baked_first_and_the_upper_one_sees_that(self):
        calls, result = self.run_bake([12, 29, 16], {12: 4000, 29: 3000, 16: 3000})
        self.assertEqual(calls[0], ([16, 29], {12, 16, 29}))  # the tights (and the blue layer) look at the skin: nothing sheer is baked yet
        self.assertEqual(calls[1], ([12], {12}))               # the suit: the tights are baked now, only the suit itself is left out
        self.assertEqual(result, (30, {12, 16, 29}))

    def test_slot_that_was_not_baked_stays_out_for_the_layers_above(self):
        calls, result = self.run_bake([12, 29], {12: 4000, 29: 3000}, {(29,): set()})
        self.assertEqual(calls[1], ([12], {12, 29}))  # the tights hang loose (no bake): they are not a surface for the suit, as before
        self.assertEqual(result[1], {12})

    def test_three_queues_run_in_ascending_order(self):
        calls, _result = self.run_bake([1, 2, 3], {1: 4000, 2: 2500, 3: 3000})
        self.assertEqual([group for group, _unbaked in calls], [[2], [3], [1]])
        self.assertEqual(calls[2][1], {1})

    def test_slot_without_queue_is_transparent_default(self):
        calls, _result = self.run_bake([1, 2, 3], {1: None, 2: 4000, 3: 2000})
        self.assertEqual([group for group, _unbaked in calls], [[3], [1], [2]])  # 2000, then 3000 for the slot with none (and for None), then 4000

    def test_groups_share_the_texels_baked_without_background(self):
        calls, _result = self.run_bake([1, 2], {1: 3000, 2: 4000})
        self.assertEqual(len(calls), 2)
        self.assertIs(self.recorder.shared[0], self.recorder.shared[1])
        self.assertIsNotNone(self.recorder.shared[0])

    def test_the_texels_and_the_baked_slots_add_up(self):
        _calls, result = self.run_bake([1, 2], {1: 3000, 2: 4000})
        self.assertEqual(result, (20, {1, 2}))


class WiringTest(unittest.TestCase):
    def test_the_routing_passes_the_render_queue_of_each_sheer_slot(self):
        self.assertIn('sheer_queues = {sheer_slot: int((slot_regions.get(sheer_slot) or {}).get("render_queue") or 3000) for sheer_slot in sheer_slots}', HELPER)
        self.assertIn("bake_see_through(joined_mesh_obj, atlas_img, sheer_slots, slot_queues=sheer_queues)", HELPER)

    def test_triangle_of_sheer_slot_not_baked_yet_is_not_surface(self):
        self.assertIn("elif slot_num not in unbaked_sheer_slots:", LAYER)
        self.assertIn("under_tris.append(tri_item)", LAYER)

    def test_a_texel_baked_with_nothing_under_it_is_no_background_for_the_layer_above(self):
        self.assertIn("if invalid_texels[hit_row, hit_col]:", LAYER)
        self.assertIn("invalid_texels[row_idx[~has_under], col_idx[~has_under]] = True", LAYER)

    def test_the_old_call_without_queues_still_works(self):
        self.assertIn("slot_queues: Optional[Dict[int, int]] = None", LAYER)


if __name__ == "__main__":
    unittest.main()
