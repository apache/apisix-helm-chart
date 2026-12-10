#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Upgrade a real Helm release that saved a disabled, nameless custom plugin."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from uuid import uuid4


CHART = Path(__file__).resolve().parents[2] / "charts/apisix"
HELM = os.environ.get("HELM", "helm")


class CustomPluginUpgradeTest(unittest.TestCase):
    def test_reuse_disabled_placeholder(self):
        namespace = "plugin-reuse-" + uuid4().hex[:12]
        subprocess.run(["kubectl", "create", "namespace", namespace], check=True)
        self.addCleanup(subprocess.run, ["kubectl", "delete", "namespace", namespace, "--wait=false"], check=True)
        helm = [HELM, "--namespace", namespace]
        saved = {"enabled": False, "plugins": [{}]}

        # The old chart needs the parent defaults for --reuse-values, but no
        # manifests or value schema to store the release in Helm's backend.
        with tempfile.TemporaryDirectory() as directory:
            old_chart = Path(directory)
            (old_chart / "Chart.yaml").write_text("apiVersion: v2\nname: apisix\nversion: 0.1.0\n", encoding="utf-8")
            shutil.copyfile(CHART / "values.yaml", old_chart / "values.yaml")
            install_flags = [
                "--set", "etcd.enabled=false,ingress-controller.enabled=false,replicaCount=0",
                "--set", "rbac.create=false,service.type=ClusterIP,apisix.admin.enabled=false",
                "--set-json", "apisix.customPlugins=" + json.dumps(saved),
            ]

            for release, flags, message in [
                ("with-schema", [], "missing property 'name'"),
                ("skip-schema", ["--skip-schema-validation"], "apisix.customPlugins.plugins[0].name must be a non-blank string"),
            ]:
                with self.subTest(release=release):
                    subprocess.run(helm + ["install", release, str(old_chart)] + install_flags,
                                   check=True, stdout=subprocess.DEVNULL)
                    upgrade = helm + ["upgrade", release, str(CHART), "--reuse-values"] + flags
                    subprocess.run(upgrade, check=True, stdout=subprocess.DEVNULL)
                    stored = subprocess.check_output(helm + ["get", "values", release, "-o", "json"])
                    self.assertEqual(json.loads(stored)["apisix"]["customPlugins"], saved)
                    result = subprocess.run(upgrade + ["--set", "apisix.customPlugins.enabled=true"],
                                            capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()
