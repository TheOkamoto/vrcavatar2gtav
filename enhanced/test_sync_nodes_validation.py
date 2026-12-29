"""Sync nodes of GTAVPhysBones.ini, counted like the plugin counts them (audit of 29/12/2026, Codex #15): the tags of a chain are the ones of the bones it ends with
(a tag written again keeps the last value, a bone cut by `bone_count` no longer counts, a bone with no tag carries 0) and the constraints of a global-only
ini are counted once."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ENHANCED = Path(__file__).resolve().parent
with patch.object(sys, "path", [str(ENHANCED), *sys.path]):
    import runtime_sync as sync


def chain(model, lines):
    return "[Chain_x]\nmodel = " + model + "\n" + "\n".join(lines) + "\n"


class SectionTagsTest(unittest.TestCase):
    def test_a_tag_written_again_keeps_the_last_value(self):
        self.assertEqual(sync.section_tags(chain("a", ["bone_count = 2", "bone_0_tag = 11", "bone_0_tag = 12", "bone_1_tag = 13"])), {12, 13})

    def test_a_bone_cut_by_bone_count_no_longer_counts(self):
        self.assertEqual(sync.section_tags(chain("a", ["bone_count = 3", "bone_0_tag = 11", "bone_1_tag = 12", "bone_2_tag = 13", "bone_count = 2"])), {11, 12})

    def test_a_bone_without_a_tag_carries_the_default_zero_and_a_tag_past_the_limit_is_ignored(self):
        self.assertEqual(sync.section_tags(chain("a", ["bone_count = 2", "bone_1_tag = 7"])), {0, 7})
        self.assertEqual(sync.section_tags(chain("a", ["bone_count = 1", "bone_0_tag = 5", "bone_99_tag = 9"])), {5})
        self.assertEqual(sync.section_tags(chain("a", ["bone_0_tag = +5"])), {5})


class SyncNodeTotalTest(unittest.TestCase):
    def refused_total(self, body, models=("a",)):
        with self.assertRaises(sync.RuntimeRefused) as caught:
            sync.validate_sync_nodes(models, body)
        return str(caught.exception)

    def body(self, chains=(), constraints=()):
        return {"Chain": list(chains), "Blink": [], "Constraint": list(constraints)}

    def test_a_global_chain_that_shares_a_tag_the_plugin_kept_is_dropped_but_not_one_whose_tag_was_overwritten_or_cut(self):
        own = [chain("a", ["bone_count = 16"] + ["bone_%d_tag = %d" % (index, 100 + index) for index in range(16)]) for _ in range(15)]
        own.append(chain("a", ["bone_count = 15"] + ["bone_%d_tag = %d" % (index, 200 + index) for index in range(15)]))  # 15 x 16 + 15 = 255 chain bones + the mouth = 256: it fits
        shares = chain("", ["bone_count = 1", "bone_0_tag = 100"])  # the model keeps tag 100: the plugin drops this global chain
        sync.validate_sync_nodes(("a",), self.body([*own, shares]))
        overwritten = chain("", ["bone_count = 1", "bone_0_tag = 5", "bone_0_tag = 6"])  # tag 5 is not kept by the model; 6 neither: it runs
        self.assertIn("257", self.refused_total(self.body([*own, overwritten])))
        cut = chain("", ["bone_count = 2", "bone_1_tag = 100", "bone_count = 1"])  # the bone with the shared tag is cut off: the global chain runs with its tag 0
        self.assertIn("257", self.refused_total(self.body([*own, cut])))

    def test_the_constraints_of_a_global_only_ini_are_counted_once(self):
        constraints = ["[Constraint_x]\nmodel = all\n"] * 128
        sync.validate_sync_nodes(("all",), self.body(constraints=constraints))  # 128 + the mouth: it fits (counted twice it did not: 257)
        self.assertIn("258", self.refused_total(self.body(constraints=constraints + ["[Constraint_y]\nmodel = all\n"] * 129), models=("all",)))


if __name__ == "__main__":
    unittest.main()
