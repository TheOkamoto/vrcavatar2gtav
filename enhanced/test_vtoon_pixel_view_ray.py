"""The overlay and the translucent pass light a pixel with the view ray of that pixel, like the Legacy, not with one camera axis for the screen.

Measured on the face of the Shinano: with the axis the MatCap highlight of the face (narrow: it falls to a quarter in 10 degrees) landed 3 to 7
degrees off at the eyes and the sum was 3 to 4 times the Legacy's on the outer ends of the lashes."""
import math
import os
import unittest

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vtoon")


def read_source(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as handle:
        return handle.read()


def pixel_ray(pixel_x, pixel_y, width, height, projection):
    """The same arithmetic as the overlay: a camera looking along +Y (right +X, up +Z)."""
    offset_x = (pixel_x - 0.5 * width) * (2.0 / (height * projection))
    offset_y = (pixel_y - 0.5 * height) * (2.0 / (height * projection))
    ray = (offset_x, 1.0, -offset_y)
    length = math.sqrt(sum(component * component for component in ray))
    return tuple(component / length for component in ray)


class PixelViewRayTest(unittest.TestCase):
    def test_overlay_builds_the_ray_from_the_pixel_and_the_projection(self):
        shader = read_source("vtoon_deferred.hlsl")
        for needle in ("asfloat(projectionBits)", "(pos.xy - 0.5 * g9Misc[15].xy) * (2.0 / (g9Misc[15].y * cameraProjection))",
                       "camBack = -chosenRay;", "camRight = normalize(cross(chosenRay, float3(0.0, 0.0, 1.0)))"):
            self.assertIn(needle, shader)
        self.assertLess(shader.index("camBack = -chosenRay;"), shader.index("float3 view = normalize(camBack);"))  # view and up follow the ray
        draw = read_source("vtoon_deferred_draw.hpp")
        self.assertIn("cameraProjection.load", draw)
        self.assertIn("std::memcpy(&lighting.allowUntagged, &projection", draw)

    def test_native_ray_variant_keeps_the_registers_of_the_native_pixel_shader(self):
        # the two native sun lighting shaders take TEXCOORD0 and TEXCOORD1 as float4 on registers 1 and 2 and light with TEXCOORD1.xyz / w: a
        # pixel shader that declares anything else there is refused at pipeline creation ("mismatched hardware registers")
        shader = read_source("vtoon_deferred.hlsl")
        self.assertIn("float4 MainDeferredOverlay(float4 pos : SV_Position, float4 screenIn : TEXCOORD0, float4 rayIn : TEXCOORD1) : SV_Target0", shader)
        self.assertIn("const float3 nativeRay = rayIn.xyz / rayIn.w;", shader)
        # w is validated BEFORE the division, and a squared length that overflows is no ray (audit 54)
        self.assertLess(shader.index("isfinite(rayIn.w) && abs(rayIn.w) > 1e-6"), shader.index("const float3 nativeRay = rayIn.xyz / rayIn.w;"))
        self.assertIn("isfinite(nativeLengthSquared)", shader)
        self.assertIn("isfinite(rebuiltLengthSquared)", shader)  # the rebuilt ray is judged the same way before it is called a ray
        # the native ray is compared with the rebuilt one only inside overlay_probe 14 (no acos on the normal path), and "nothing to compare"
        # is blue, not black (black means the two rays agree)
        probe14 = shader[shader.index("overlayProbe == 14u"):]
        probe14 = probe14[:probe14.index("else if (overlayProbe == 13u)")]
        self.assertIn("haveNative && haveRebuilt", probe14)
        self.assertIn("acos(clamp(dot(rebuiltRay, nativeUnit), -1.0, 1.0))", probe14)
        self.assertIn("float3(0.0, 0.0, 1.0)", probe14)
        self.assertEqual(shader.count("acos("), 2)  # probe 14 and probe 13: nothing else on the normal path
        self.assertNotIn("rayDifferenceDegrees", shader)
        script = read_source("build_trace.bat")
        self.assertIn("-D VTOON_NATIVE_RAY=1 -E MainDeferredOverlay", script)
        self.assertIn("-Vn g_deferredOverlayRay", script)
        pipelines = read_source("vtoon_overlay_pipelines.hpp")
        self.assertIn("p.pixelKey == 0x827A3A77CD287E5Bull || p.pixelKey == 0xDEDC7E2F4BF9F163ull", pipelines)
        # a refused variant falls back to the rebuilt ray, and the alternative pair (inputs not known) never takes the native one
        self.assertIn("the native ray variant was refused", pipelines)
        native_condition = pipelines[pipelines.index("const bool nativeRayOk"):]
        native_condition = native_condition[:native_condition.index(";")]
        self.assertNotIn("EF350B078FF9A934", native_condition)  # the alternative pair never takes the native variant
        self.assertEqual(native_condition.count("0x"), 2)
        # the reason of a refusal is kept before the fallback overwrites it, and it is in the log
        self.assertLess(pipelines.index("deferredRayRefusedStatus.store(entry.status"), pipelines.index("the native ray variant was refused"))
        self.assertIn("defRay=%u(refused=%u hr=0x%08X)", read_source("vtoon_asi.cpp"))

    def test_translucent_pass_uses_its_world_position_ray(self):
        shader = read_source("vtoon_material.hlsl")
        self.assertIn("camBack = -rayDirN;", shader)
        self.assertIn("camRight = normalize(cross(rayDirN, float3(0.0, 0.0, 1.0)))", shader)

    def test_audit_41_hardening(self):
        # the CSM taps stay inside the rows of the mask (the mask is allocated for 4K, the screen height can be larger)
        deferred = read_source("vtoon_deferred.hlsl")
        self.assertIn("SoftVToonCsm(px, int2(maskW, maskH), frameTag, charBank)", deferred)
        self.assertNotIn("int2(maskW, int(g9Misc[15].y))", deferred)
        # an invalid near clip must not switch the per-pixel ray off: the projection needs the fov only
        scene = read_source("vtoon_scene.hpp")
        self.assertIn("const bool fovSane", scene)
        self.assertIn("cameraProjection.store(fovSane", scene)
        # the raw alpha probe reads the atlas, not the boosted opacity; the probes are named in the logs
        self.assertIn("float4(texel.a, texel.a, texel.a, 1.0)", read_source("vtoon_material.hlsl"))
        asi = read_source("vtoon_asi.cpp")
        self.assertIn("alpha_probe=%u overlay_probe=%u restart-only", asi)
        self.assertIn("WARNING: alpha_probe=%u overlay_probe=%u are ON", asi)

    def test_ray_geometry_matches_the_reference_points(self):
        projection = 1.0 / math.tan(math.radians(28.0) * 0.5)  # a 28 degree vertical fov, like the 70 cm close-up
        centre = pixel_ray(960, 540, 1920, 1080, projection)
        self.assertAlmostEqual(centre[0], 0.0, places=6)
        self.assertAlmostEqual(centre[2], 0.0, places=6)
        top = pixel_ray(960, 0, 1920, 1080, projection)  # the top edge is half the vertical fov above the axis
        self.assertAlmostEqual(math.degrees(math.asin(top[2])), 14.0, delta=0.01)
        eye = pixel_ray(960 + 250, 540 - 60, 1920, 1080, projection)  # an eye, a few degrees off the axis
        self.assertTrue(2.0 < math.degrees(math.acos(eye[1])) < 8.0)


if __name__ == "__main__":
    unittest.main()
