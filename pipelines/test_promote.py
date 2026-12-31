from pathlib import Path
import tempfile
import unittest

from promote import promote

REPO = "registry.azurecr.io/meal/meal-api"
COMMIT = "a" * 40
IMAGE = REPO + "@sha256:" + "b" * 64
PENDING = REPO + ":pending-release"


class PromotionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Path(temp.name)
        self.artifact = self.app / "images.env"
        self.release = f"SOURCE_COMMIT={COMMIT}\nMEAL_API_IMAGE={IMAGE}\n"
        self.artifact.write_text(self.release)
        self.kustomization = self.app / "kustomization.yaml"
        self.kustomization.write_text("resources: [deployment.yaml]\n")
        self.path = self.app / "deployment.yaml"
        self.original = f"""apiVersion: apps/v1
kind: Deployment
metadata: {{name: meal-api}}
spec:
  replicas: 0  # enabled independently
  template:
    spec:
      containers:
        - name: meal-api
          image: {PENDING}
        - name: helper
          image: helper:test
""".replace("\n", "\r\n").encode()
        self.path.write_bytes(self.original)

    def apply_release(self):
        promote(self.artifact, self.app, REPO, COMMIT)

    def test_bootstrap_and_retry_preserve_other_bytes(self):
        expected = self.original.replace(PENDING.encode(), IMAGE.encode())
        for _ in range(2):
            self.apply_release()
            self.assertEqual(self.path.read_bytes(), expected)

    def test_active_release_keeps_scale(self):
        old = (REPO + "@sha256:" + "c" * 64).encode()
        active = self.original.replace(b"replicas: 0", b"replicas: 3").replace(PENDING.encode(), old)
        self.path.write_bytes(active)
        self.apply_release()
        self.assertEqual(self.path.read_bytes(), active.replace(old, IMAGE.encode()))

    def test_reject_invalid_artifacts_before_editing(self):
        for bad in (self.release.replace(COMMIT, "d" * 40), self.release.replace(REPO, "other"),
                    self.release.rstrip()[:-1], self.release.replace(IMAGE, REPO + ":latest"),
                    self.release + "EXTRA=value\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.artifact.write_text(bad)
                self.apply_release()
            self.assertEqual(self.path.read_bytes(), self.original)

    def test_reject_unexpected_deployment(self):
        for bad in (self.original.replace(b"replicas: 0", b"replicas: 1"),
                    self.original.replace(b"helper:test", PENDING.encode()),
                    self.original.replace(PENDING.encode(), b"other:latest"),
                    self.original.replace(b"meal-api", b"platform-acceptance")):
            self.path.write_bytes(bad)
            with self.assertRaises(ValueError):
                self.apply_release()
            self.assertEqual(self.path.read_bytes(), bad)

    def test_rendered_override_rolls_back(self):
        self.kustomization.write_text("resources: [deployment.yaml]\nreplicas:\n- name: meal-api\n  count: 2\n")
        with self.assertRaisesRegex(ValueError, "Rendered"):
            self.apply_release()
        self.assertEqual(self.path.read_bytes(), self.original)
