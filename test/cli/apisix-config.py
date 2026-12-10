#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check APISIX configuration with the actual Helm 3 and 4 CLI flag parsers."""

import json
import os
from pathlib import Path
import subprocess
import unittest

import yaml


CHART = Path(__file__).resolve().parents[2] / "charts/apisix"
HELM = os.environ.get("HELM", "helm")
SWITCH = "apisix.disableUpstreamHealthcheck"
PLUGIN_LIST = "apisix.customPlugins.plugins"


def render(*flags):
    return subprocess.run(
        [HELM, "template", "config-test", str(CHART), "--set", "etcd.enabled=false",
         "--show-only", "templates/configmap.yaml", "--show-only", "templates/deployment.yaml",
         *flags],
        capture_output=True, text=True,
    )


class ApisixConfigFlagsTest(unittest.TestCase):
    def manifests(self, *flags):
        result = render(*flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        return {doc["kind"]: doc for doc in yaml.safe_load_all(result.stdout) if doc}

    def test_healthcheck_flag(self):
        key = "disable_upstream_healthcheck"
        for flags, expected in [((), None), (("--set", SWITCH + "=true"), True),
                                (("--set", SWITCH + "=false"), False)]:
            with self.subTest(flags=flags):
                config = yaml.safe_load(self.manifests(*flags)["ConfigMap"]["data"]["config.yaml"])
                self.assertIsInstance(config["apisix"], dict)
                if expected is None:
                    self.assertNotIn(key, config["apisix"])
                else:
                    self.assertIs(config["apisix"][key], expected)

    def test_mixed_plugins_and_numeric_configmap_name(self):
        path = "/opt/custom/apisix/plugins/mounted-plugin.lua"
        plugins = [
            {"name": "image-plugin"},
            {"name": "mounted-plugin", "configMap": {
                "name": " 123 ", "mounts": [{"key": "plugin.lua", "path": path}],
            }},
        ]
        docs = self.manifests(
            "--set", "apisix.customPlugins.enabled=true", "--set-json", 'apisix.plugins=["proxy-rewrite"]',
            "--set-json", PLUGIN_LIST + "=" + json.dumps(plugins),
        )
        config = yaml.safe_load(docs["ConfigMap"]["data"]["config.yaml"])
        self.assertEqual(config["plugins"], ["proxy-rewrite", "image-plugin", "mounted-plugin"])
        pod = docs["Deployment"]["spec"]["template"]["spec"]
        container = next(c for c in pod["containers"] if c["name"] == "apisix")
        self.assertEqual([v for v in pod["volumes"] if v["name"].startswith("plugin-")],
                         [{"name": "plugin-123", "configMap": {"name": "123"}}])
        self.assertEqual([m for m in container["volumeMounts"] if m["name"].startswith("plugin-")],
                         [{"name": "plugin-123", "mountPath": path, "subPath": "plugin.lua"}])

    def test_flag_type_errors(self):
        plugin_flags = ["--set", "apisix.customPlugins.enabled=true",
                        "--set", PLUGIN_LIST + "[0].name=image-plugin", "--set"]
        cases = [
            (["--set-string", SWITCH + "=true"], SWITCH + " must be a boolean"),
            (plugin_flags + [PLUGIN_LIST + "[0].configMap=false"], "configMap must be an object"),
            (plugin_flags + [PLUGIN_LIST + "[0].configMap.name=123"], "configMap.name must be a string"),
        ]
        for flags, error in cases:
            with self.subTest(flags=flags):
                result = render(*flags)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)


if __name__ == "__main__":
    unittest.main()
