#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Upgrade releases with custom plugin values accepted by older charts."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

import yaml


CHART = Path(__file__).resolve().parents[2] / "charts/apisix"
HELM = os.environ.get("HELM", "helm")


class CustomPluginUpgradeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        version = "3.1.0"
        subprocess.run([HELM, "pull", "apisix/apisix", "--version", version, "--destination", directory.name],
                       check=True)
        cls.old_chart = str(Path(directory.name) / f"apisix-{version}.tgz")

    def setUp(self):
        self.namespace = "plugin-reuse-" + uuid4().hex[:12]
        subprocess.run(["kubectl", "create", "namespace", self.namespace], check=True)
        self.addCleanup(subprocess.run, ["kubectl", "delete", "namespace", self.namespace, "--wait=false"], check=True)
        self.helm = [HELM, "--namespace", self.namespace]
        self.kubectl = ["kubectl", "--namespace", self.namespace]

    def install_legacy(self, release, *flags):
        subprocess.run(self.helm + [
            "install", release, self.old_chart,
            "--set", "etcd.enabled=false,ingress-controller.enabled=false,replicaCount=0",
            "--set", "rbac.create=false,service.type=ClusterIP,apisix.admin.enabled=false", *flags,
        ], check=True, stdout=subprocess.DEVNULL)

    def live_config(self, release):
        data = subprocess.check_output(self.kubectl + ["get", "configmap", release + "-apisix", "-o", "json"])
        return yaml.safe_load(json.loads(data)["data"]["config.yaml"])

    def assert_plugin_files_mounted(self, release, path="/opt/custom/apisix/plugins/mounted-plugin.lua", key="handler.lua"):
        workload = subprocess.check_output(self.kubectl + ["get", "deployment", release + "-apisix", "-o", "json"])
        pod = json.loads(workload)["spec"]["template"]["spec"]
        container = next(c for c in pod["containers"] if c["name"] == "apisix")
        volume = next(v for v in pod["volumes"] if v["name"] == "plugin-plugin-files")
        self.assertEqual(volume["configMap"]["name"], "plugin-files")
        mount = {"name": "plugin-plugin-files", "mountPath": path}
        if key is not None:
            mount["subPath"] = key
        self.assertIn(mount, container["volumeMounts"])

    def test_reuse_disabled_placeholder(self):
        saved = {"enabled": False, "plugins": [{}]}
        for release, flags, message in [
            ("with-schema", [], "missing property 'name'"),
            ("skip-schema", ["--skip-schema-validation"], "apisix.customPlugins.plugins[0].name must be a non-blank string"),
        ]:
            with self.subTest(release=release):
                self.install_legacy(release, "--set-json", "apisix.customPlugins=" + json.dumps(saved))
                upgrade = self.helm + ["upgrade", release, str(CHART), "--reuse-values"] + flags
                subprocess.run(upgrade, check=True, stdout=subprocess.DEVNULL)
                stored = subprocess.check_output(self.helm + ["get", "values", release, "-o", "json"])
                self.assertEqual(json.loads(stored)["apisix"]["customPlugins"], saved)
                result = subprocess.run(upgrade + ["--set", "apisix.customPlugins.enabled=true"],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_reuse_mount_only_entry_with_full_configuration(self):
        fixtures = CHART / "tests/custom-plugins"
        self.install_legacy("mount-only", "--values", str(fixtures / "mount-only.yaml"),
                            "--values", str(fixtures / "full-config-mount.yaml"))
        upgrade = self.helm + ["upgrade", "mount-only", str(CHART), "--reuse-values"]
        subprocess.run(upgrade, check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(self.live_config("mount-only")["plugins"], ["mounted-plugin"])
        self.assert_plugin_files_mounted("mount-only")
        result = subprocess.run(upgrade + ["--set", "apisix.fullCustomConfig.enabled=false",
                                           "--set-json", 'apisix.plugins=["proxy-rewrite"]'],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing property 'name'", result.stderr)

    def test_reuse_mount_only_entry_with_default_plugin_list(self):
        fixture = CHART / "tests/custom-plugins/mount-only.yaml"
        for release, flags, message in [
            ("default-list", [], "missing property 'name'"),
            ("default-list-skip", ["--skip-schema-validation"], "must be a non-blank string"),
        ]:
            with self.subTest(release=release):
                self.install_legacy(release, "--values", str(fixture))
                self.assert_plugin_files_mounted(release)
                self.assertNotIn("plugins", self.live_config(release))
                upgrade = self.helm + ["upgrade", release, str(CHART), "--reuse-values"] + flags
                subprocess.run(upgrade, check=True, stdout=subprocess.DEVNULL)
                config = self.live_config(release)
                self.assertIsInstance(config["apisix"], dict)
                self.assertNotIn("plugins", config)
                self.assert_plugin_files_mounted(release)
                result = subprocess.run(upgrade + ["--set-json", 'apisix.plugins=["proxy-rewrite"]'],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_reuse_mount_only_directory(self):
        release = "directory"
        self.install_legacy(release, "--values", str(CHART / "tests/custom-plugins/mount-directory.yaml"))
        self.assert_plugin_files_mounted(release, "/opt/custom/apisix/plugins", key=None)
        subprocess.run(self.helm + ["upgrade", release, str(CHART), "--reuse-values"], check=True)
        self.assert_plugin_files_mounted(release, "/opt/custom/apisix/plugins", key=None)
        self.assertNotIn("plugins", self.live_config(release))

    def test_reuse_plugin_name_with_trailing_space(self):
        saved = {"enabled": True, "plugins": [{
            "name": "my-plugin ", "attrs": {"enabled": True}, "configMap": {"name": "", "mounts": []},
        }]}
        self.install_legacy("trailing-space", "--set-json", 'apisix.plugins=["proxy-rewrite"]',
                            "--set-json", "apisix.customPlugins=" + json.dumps(saved))
        subprocess.run(self.helm + ["upgrade", "trailing-space", str(CHART), "--reuse-values"],
                       check=True, stdout=subprocess.DEVNULL)
        config = self.live_config("trailing-space")
        self.assertEqual(config["plugins"], ["proxy-rewrite", "my-plugin"])
        self.assertEqual(config["plugin_attr"]["my-plugin"], {"enabled": True})
        self.assertNotIn("my-plugin ", config["plugin_attr"])


if __name__ == "__main__":
    unittest.main()
