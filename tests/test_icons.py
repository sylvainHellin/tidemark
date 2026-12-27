"""The generated icons follow their two sources in template/icon."""
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PUBLIC = REPO / "apps/ui/public"


class Icons(unittest.TestCase):
    def test_the_svg_copies_match_the_small_drawing(self):
        small = (REPO / "template/icon/icon-small.svg").read_text().replace('rx="0"', 'rx="14"', 1)
        for copy in (PUBLIC / "favicon.svg", REPO / "apps/ui/src/logo.svg"):
            self.assertTrue(copy.is_file(), f"{copy} is missing: run template/icon/build.py")
            self.assertEqual(copy.read_text(), small, f"{copy} is stale: run template/icon/build.py")

    def test_the_sidebar_mark_comes_from_inside_the_app_so_the_stale_build_check_sees_it(self):
        self.assertIn("import logo from '../logo.svg'", (REPO / "apps/ui/src/components/shell.tsx").read_text())

    def test_a_round_android_mask_gets_its_own_file(self):
        icons = json.loads((PUBLIC / "manifest.webmanifest").read_text())["icons"]
        masked = [i["src"] for i in icons if i.get("purpose") == "maskable"]
        self.assertEqual(masked, ["icon-maskable-512.png"])
        self.assertTrue((PUBLIC / masked[0]).is_file())


if __name__ == "__main__":
    unittest.main()
