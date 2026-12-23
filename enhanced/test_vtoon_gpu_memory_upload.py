"""The data buffers the shaders read per pixel (fur, bump maps, profiles, emission) must live in GPU memory, not in an upload heap.

A fin pass that read the fur noise out of an upload heap crossed the PCIe bus on every load and cost 100+ ms a frame in game (probe 4: the cut
alone, 10 and 4 FPS; the same fins writing constants ran at 79 and 72 FPS). UploadBytesBuffer now stages in an upload heap, copies to a default
heap buffer on a queue of its own and waits for the fence; a failed copy keeps the staging buffer so the sidecar still works.
"""
import os
import re
import unittest

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vtoon")


class GpuMemoryUploadTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(HERE, "vtoon_bump_gen9.hpp"), encoding="utf-8") as handle:
            self.source = handle.read()
        with open(os.path.join(HERE, "vtoon_gen9.hpp"), encoding="utf-8") as handle:
            self.panels = handle.read()

    def test_copy_goes_through_default_heap_buffer(self):
        body = self.panels[self.panels.index("CopyToGpuMemory("):self.panels.index("inline constexpr SIZE_T kPanelBankBytes")]
        self.assertIn("D3D12_HEAP_TYPE_DEFAULT", body)
        self.assertIn("CopyBufferRegion", body)
        self.assertIn("D3D12_RESOURCE_STATE_GENERIC_READ", body)
        self.assertIn("SetEventOnCompletion", body)
        self.assertIn("WaitForSingleObject", body)

    def test_upload_prefers_the_gpu_copy_and_keeps_the_staging_buffer_as_fallback(self):
        body = self.source[self.source.index("inline HRESULT UploadBytesBuffer("):]
        body = body[:body.index("\n}\n")]
        self.assertRegex(body, r"outRes\s*=\s*gpuCopy\s*\?\s*gpuCopy\s*:\s*staging")

    def test_copy_that_may_still_run_is_never_released(self):
        body = self.panels[self.panels.index("CopyToGpuMemory("):self.panels.index("inline constexpr SIZE_T kPanelBankBytes")]
        self.assertLess(body.index("CreateEventW"), body.index("ExecuteCommandLists"))  # nothing can fail unrecoverably after the submit
        for name in ("queue", "allocator", "list", "fence", "gpuBuffer"):
            self.assertIn(name + ".Detach();", body)

    def test_panels_and_masks_also_take_the_gpu_copy(self):
        body = self.panels[self.panels.index("inline HRESULT Upload("):self.panels.index("inline char lastExtendErr")]
        self.assertIn("CopyToGpuMemory(device", body)
        self.assertRegex(body, r"masks\s*=\s*gpuCopy\s*\?\s*gpuCopy\s*:\s*staging")

    def test_fur_log_reports_where_the_data_lives(self):
        with open(os.path.join(HERE, "vtoon_asi.cpp"), encoding="utf-8") as handle:
            self.assertRegex(handle.read(), r"Fur HRESULT=.*gpuMemory=%d")


if __name__ == "__main__":
    unittest.main()
