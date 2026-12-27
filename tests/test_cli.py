import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from shadowbuilder.cli import make_parser


class ParserTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kernel = Path(folder.name) / "se.bin"
        self.kernel.write_bytes(b"SE")
        self.patches = Path(folder.name) / "patches.bin"
        self.patches.write_bytes(b"\xff\xff\xff\xff")

    def test_defaults(self):
        args = make_parser().parse_args([str(self.kernel)])
        self.assertEqual(args.kernel, self.kernel)
        self.assertIsNone(args.patches)
        self.assertFalse(args.patch_sb)
        self.assertEqual(args.output, Path("xboxromw2d.bin"))

    def test_all_options(self):
        args = make_parser().parse_args(
            [str(self.kernel), "-p", str(self.patches), "--patch-sb", "-o", "out.bin"]
        )
        self.assertEqual(args.patches, self.patches)
        self.assertTrue(args.patch_sb)
        self.assertEqual(args.output, Path("out.bin"))

    def test_missing_kernel_file(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
            make_parser().parse_args(["missing.bin"])
        self.assertIn("file not found: missing.bin", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
