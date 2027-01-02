import unittest

from release_version import release_version


def project(version):
    return f'[project]\nversion = "{version}"\n'.encode()


class ReleaseVersionTest(unittest.TestCase):
    def test_unchanged(self):
        self.assertEqual(release_version(project("0.56.1"), project("0.56.1") + b"# edit"), "")

    def test_increase(self):
        for old, new in [("0.56.9", "0.56.10"), ("0.56.1", "0.57.0rc1"), ("0.57.0rc1", "0.57.0")]:
            self.assertEqual(release_version(project(old), project(new)), new)

    def test_reject_invalid_bumps(self):
        for new in ["0.56.0", "0.56.2+private", "v0.56.2", "invalid"]:
            with self.assertRaises(ValueError):
                release_version(project("0.56.1"), project(new))
