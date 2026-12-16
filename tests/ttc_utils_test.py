# Copyright 2026 Google Inc. All Rights Reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Tests for ttc_utils.py."""

import os
import tempfile
import unittest

from fontTools.ttLib import newTable
from fontTools.ttLib.ttCollection import TTCollection

from hb_input_test import make_font
from nototools import ttc_utils


def _make_ttc(ttc_path, ps_names):
    """Build a minimal .ttc file containing fonts with the given PostScript names."""
    ttc = TTCollection()
    for ps_name in ps_names:
        font = make_font("")
        if ps_name is not None:
            name_table = newTable("name")
            name_table.names = []
            name_table.setName(ps_name, 6, 3, 1, 0x409)
            font["name"] = name_table
        ttc.fonts.append(font)
    ttc.save(ttc_path)


class TtcUtilsTest(unittest.TestCase):
    def test_valid_filenames_and_extract(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            ttc_path = os.path.join(tmp_dir, "valid.ttc")
            out_dir = os.path.join(tmp_dir, "out")
            _make_ttc(ttc_path, ["NotoSans-Bold", "NotoSans", "Noto_Sans1.0-Regular"])

            expected = [
                "NotoSans-Bold.ttf",
                "NotoSans-Regular.ttf",
                "Noto_Sans1.0-Regular.ttf",
            ]
            self.assertEqual(ttc_utils.ttcfile_filenames(ttc_path), expected)
            self.assertEqual(ttc_utils.ttcfile_extract(ttc_path, out_dir), expected)
            self.assertEqual(sorted(os.listdir(out_dir)), sorted(expected))

    def test_missing_postscript_name_fallback(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            ttc_path = os.path.join(tmp_dir, "nameless.ttc")
            out_dir = os.path.join(tmp_dir, "out")
            _make_ttc(ttc_path, [None, ""])

            self.assertEqual(
                ttc_utils.ttcfile_filenames(ttc_path),
                ["<unknown ttf>", "<unknown ttf>"],
            )
            expected = ["font0.ttf", "font1.ttf"]
            self.assertEqual(ttc_utils.ttcfile_extract(ttc_path, out_dir), expected)
            self.assertEqual(sorted(os.listdir(out_dir)), expected)

    def test_extract_and_rebuild_namesfile_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            ttc_path = os.path.join(tmp_dir, "sample.ttc")
            out_dir = os.path.join(tmp_dir, "out")
            rebuilt_path = os.path.join(tmp_dir, "rebuilt.ttc")
            _make_ttc(ttc_path, ["NotoSans-Regular", "NotoSans-Bold"])

            ttc_utils.ttcfile_extract_and_write_namesfile(ttc_path, out_dir)
            namesfile = ttc_utils.ttc_namesfile_name(ttc_path)
            ttc_utils.ttcfile_build_from_namesfile(
                rebuilt_path, out_dir, namesfile_name=namesfile
            )
            self.assertEqual(
                ttc_utils.ttcfile_filenames(rebuilt_path),
                ["NotoSans-Regular.ttf", "NotoSans-Bold.ttf"],
            )

    def test_rejects_path_traversal_and_unsafe_ps_names(self):
        with tempfile.TemporaryDirectory() as base_dir:
            payloads = [
                "../escaped-font",
                "../../escaped-font",
                os.path.join(base_dir, "abs_escaped-font"),
                "..\\..\\escaped-font",
                "subdir/escaped-font",
                "subdir\\escaped-font",
                ".",
                "..",
                "..-",
                ".bashrc",
                "foo..bar-Regular",
                "..\uff0fescaped-font",
                "foo\uff3cbar",
                "NotoSans-Regular\n",
                "NotoSans\n../evil",
                "NotoSans\x00evil",
                "NotoSans#comment",
                "[fonts]/evil",
                "-flag-Regular",
                "C:evil",
            ]
            for index, ps_name in enumerate(payloads):
                with self.subTest(ps_name=ps_name):
                    case_dir = os.path.join(base_dir, "case_%d" % index)
                    nested_dir = os.path.join(case_dir, "a", "b")
                    os.makedirs(nested_dir)
                    ttc_path = os.path.join(case_dir, "evil.ttc")
                    out_dir = os.path.join(nested_dir, "out")
                    _make_ttc(ttc_path, [ps_name])

                    ttc = TTCollection(ttc_path)
                    try:
                        with self.assertRaises(ValueError):
                            ttc_utils.ttfont_filename(ttc.fonts[0])
                    finally:
                        ttc.close()

                    with self.assertRaises(ValueError):
                        ttc_utils.ttcfile_extract(ttc_path, out_dir)

                    self.assertEqual(os.listdir(out_dir), [])
                    for root, _, files in os.walk(case_dir):
                        for name in files:
                            self.assertEqual(os.path.join(root, name), ttc_path)
                    self.assertFalse(
                        os.path.exists(os.path.join(base_dir, "abs_escaped-font.ttf"))
                    )

    def test_atomic_validation_leaves_no_partial_files(self):
        with tempfile.TemporaryDirectory() as base_dir:
            ttc_path = os.path.join(base_dir, "mixed.ttc")
            out_dir = os.path.join(base_dir, "nested", "out")
            _make_ttc(ttc_path, ["NotoSans-Regular", "../escaped-font"])

            with self.assertRaises(ValueError):
                ttc_utils.ttcfile_extract(ttc_path, out_dir)

            self.assertEqual(os.listdir(out_dir), [])
            self.assertFalse(
                os.path.exists(os.path.join(base_dir, "nested", "escaped-font.ttf"))
            )

    def test_rejects_symlink_escape_in_output_dir(self):
        with tempfile.TemporaryDirectory() as base_dir:
            ttc_path = os.path.join(base_dir, "valid.ttc")
            out_dir = os.path.join(base_dir, "out")
            os.makedirs(out_dir)
            outside_target = os.path.join(base_dir, "outside.ttf")
            os.symlink(outside_target, os.path.join(out_dir, "NotoSans-Regular.ttf"))
            _make_ttc(ttc_path, ["NotoSans-Regular"])

            with self.assertRaises(ValueError):
                ttc_utils.ttcfile_extract(ttc_path, out_dir)

            self.assertFalse(os.path.exists(outside_target))

    def test_rejects_sibling_prefix_symlink_escape(self):
        with tempfile.TemporaryDirectory() as base_dir:
            out_dir = os.path.join(base_dir, "out")
            sibling_dir = os.path.join(base_dir, "out_evil")
            os.makedirs(out_dir)
            os.makedirs(sibling_dir)
            sibling_target = os.path.join(sibling_dir, "NotoSans-Regular.ttf")
            os.symlink(sibling_target, os.path.join(out_dir, "NotoSans-Regular.ttf"))

            with self.assertRaises(ValueError):
                ttc_utils._safe_output_path(out_dir, "NotoSans-Regular.ttf")

    def test_rejects_unsafe_namesfile_name(self):
        with tempfile.TemporaryDirectory() as base_dir:
            ttc_path = os.path.join(base_dir, "valid.ttc")
            out_dir = os.path.join(base_dir, "out")
            _make_ttc(ttc_path, ["NotoSans-Regular"])

            with self.assertRaises(ValueError):
                ttc_utils.ttcfile_extract_and_write_namesfile(
                    ttc_path, out_dir, namesfile_name="../escaped_names.txt"
                )

            self.assertFalse(
                os.path.exists(os.path.join(base_dir, "escaped_names.txt"))
            )
            self.assertFalse(os.path.exists(out_dir))


if __name__ == "__main__":
    unittest.main()
