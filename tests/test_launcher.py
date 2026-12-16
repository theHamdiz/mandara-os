"""Run /usr/bin/mandara against a temporary image and /var, with stand-in
binaries, to check how it seeds the shell and its companions."""

import pathlib
import subprocess
import tempfile
import unittest


REPO = pathlib.Path(__file__).resolve().parents[1]
LAUNCHER = REPO / "system_files/usr/bin/mandara"
COMPANIONS = ("mandara-agent", "mandara-wallgen", "mandara-boot-look")


def stand_in(path, version, fails=False):
    """An executable that answers --version and says who ran when started."""
    status = "exit 1" if fails else "exit 0"
    path.write_text(
        "#!/bin/sh\n"
        f'[ "$1" = --version ] && {{ echo "mandara {version} (test)"; exit 0; }}\n'
        '[ "$1" = msg ] && exit 1\n'
        f'echo "{path.name} {version} $*"\n'
        f"{status}\n"
    )
    path.chmod(0o755)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.image = root / "usr/lib/mandara"
        self.var = root / "var/lib/mandara/bin"
        self.image.mkdir(parents=True)
        self.var.mkdir(parents=True)
        self.launcher = root / "mandara"
        self.launcher.write_text(
            LAUNCHER.read_text()
            .replace("/usr/lib/mandara", str(self.image))
            .replace("/var/lib/mandara", str(root / "var/lib/mandara"))
        )

    def tearDown(self):
        self.tmp.cleanup()

    def image_of(self, version, companions=COMPANIONS):
        (self.image / "VERSION").write_text(f"{version}\n")
        stand_in(self.image / "mandara-bin", version)
        for name in companions:
            stand_in(self.image / name, version)

    def live(self, version, stamp, companions=COMPANIONS, fails=False):
        stand_in(self.var / "mandara", version, fails)
        (self.var / ".seeded-from").write_text(f"{stamp}\n")
        for name in companions:
            stand_in(self.var / name, version)

    def run_launcher(self, *args):
        return subprocess.run(
            ["sh", str(self.launcher), *args], capture_output=True, text=True, check=False
        )

    def version(self, name):
        path = self.var / name
        if not path.exists():
            return None
        return subprocess.run([str(path), "--version"], capture_output=True, text=True).stdout.split()[1]

    def test_first_start_seeds_the_shell_and_companions(self):
        self.image_of("0.54.0")
        # The copy runs (it is the image's binary, so it says mandara-bin).
        self.assertEqual(self.run_launcher("hello").stdout, "mandara-bin 0.54.0 hello\n")
        for name in ("mandara", *COMPANIONS):
            self.assertEqual(self.version(name), "0.54.0", name)
            self.assertEqual((self.var / name).stat().st_mode & 0o777, 0o775, name)
        self.assertEqual((self.var / ".companions-from").read_text(), "0.54.0\n")

    def test_an_image_without_companions_seeds_only_the_shell(self):
        self.image_of("0.53.0", companions=())
        self.run_launcher("--version")
        self.assertEqual(self.version("mandara"), "0.53.0")
        self.assertEqual([self.version(name) for name in COMPANIONS], [None] * 3)

    def test_a_newer_image_replaces_the_copy_and_its_companions(self):
        self.image_of("0.54.0")
        self.live("0.53.0", "0.53.0", companions=("mandara-agent",))
        self.run_launcher("--version")
        for name in ("mandara", *COMPANIONS):
            self.assertEqual(self.version(name), "0.54.0", name)

    def test_a_newer_self_update_keeps_its_own_companions(self):
        self.image_of("0.54.0")
        self.live("0.55.0", "0.53.0", companions=("mandara-agent",))
        self.run_launcher("--version")
        self.assertEqual(self.version("mandara"), "0.55.0")
        self.assertEqual(self.version("mandara-agent"), "0.55.0")
        self.assertIsNone(self.version("mandara-wallgen"))
        self.assertEqual((self.var / ".seeded-from").read_text(), "0.54.0\n")

    def test_a_copy_without_companions_at_the_image_version_gets_them_once(self):
        # Seeded from an image of the same version built before companions.
        self.image_of("0.54.0")
        self.live("0.54.0", "0.54.0", companions=())
        (self.var / "mandara-agent").write_text("#!/bin/sh\necho mine\n")
        self.run_launcher("--version")
        self.assertEqual((self.var / "mandara-agent").read_text(), "#!/bin/sh\necho mine\n")
        self.assertEqual(self.version("mandara-wallgen"), "0.54.0")
        self.assertEqual(self.version("mandara-boot-look"), "0.54.0")
        # Removed in Studio afterwards: it stays removed.
        (self.var / "mandara-wallgen").unlink()
        self.run_launcher("--version")
        self.assertIsNone(self.version("mandara-wallgen"))

    def test_a_failing_self_update_goes_back_with_the_image_companions(self):
        self.image_of("0.54.0")
        self.live("0.55.0", "0.54.0", fails=True)
        (self.var / ".companions-from").write_text("0.54.0\n")
        result = self.run_launcher()
        self.assertEqual(result.stdout, "mandara 0.55.0 \nmandara-bin 0.54.0 \n")
        for name in ("mandara", *COMPANIONS):
            self.assertEqual(self.version(name), "0.54.0", name)


if __name__ == "__main__":
    unittest.main()
