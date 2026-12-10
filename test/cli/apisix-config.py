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

    def test_single_image_or_configmap_plugin(self):
        path = "/opt/custom/apisix/plugins/on.lua"
        for mounted in (False, True):
            with self.subTest(mounted=mounted):
                flags = [
                    "--set", "apisix.customPlugins.enabled=true",
                    "--set-json", 'apisix.plugins=["proxy-rewrite"]',
                    "--set-string", PLUGIN_LIST + "[0].name=on",
                ]
                if mounted:
                    flags.extend(["--set", PLUGIN_LIST + "[0].attrs.enabled=true",
                                  "--set", PLUGIN_LIST + "[0].configMap.name=code",
                                  "--set", PLUGIN_LIST + "[0].configMap.mounts[0].key=on.lua",
                                  "--set", PLUGIN_LIST + "[0].configMap.mounts[0].path=" + path])
                docs = self.manifests(*flags)
                config = yaml.safe_load(docs["ConfigMap"]["data"]["config.yaml"])
                self.assertEqual(config["plugins"], ["proxy-rewrite", "on"])
                self.assertEqual(config.get("plugin_attr", {}).get("on"), {"enabled": True} if mounted else None)
                pod = docs["Deployment"]["spec"]["template"]["spec"]
                container = next(c for c in pod["containers"] if c["name"] == "apisix")
                volumes = [v for v in pod["volumes"] if v["name"].startswith("plugin-")]
                mounts = [m for m in container["volumeMounts"] if m["name"].startswith("plugin-")]
                self.assertEqual(volumes, [{"name": "plugin-code", "configMap": {"name": "code"}}] if mounted else [])
                self.assertEqual(mounts, [{"name": "plugin-code", "subPath": "on.lua", "mountPath": path}] if mounted else [])

    def test_plugin_name_schema(self):
        cases = [
            ({}, "missing property 'name'"),
            ({"attrs": {"enabled": True}}, "missing property 'name'"),
            ({"name": ""}, "does not match pattern"),
            ({"name": " \t "}, "does not match pattern"),
            ({"name": 123}, "want string"),
            ({"name": None}, "want string"),
        ]
        for plugin, error in cases:
            with self.subTest(plugin=plugin):
                result = render("--set", "apisix.customPlugins.enabled=true",
                                "--set-json", PLUGIN_LIST + "=" + json.dumps([plugin]))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("/apisix/customPlugins/plugins/0", result.stderr)
                self.assertIn(error, result.stderr)

        # The schema regex in the Helm SDK uses ASCII whitespace. The template
        # checks Unicode whitespace even when Helm accepts it at the schema stage.
        result = render("--set", "apisix.customPlugins.enabled=true",
                        "--set-string", PLUGIN_LIST + "[0].name=\u00a0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(PLUGIN_LIST + "[0].name must be a non-blank string", result.stderr)

    def test_numeric_name_from_values_file(self):
        fixture = CHART / "tests/custom-plugins/numeric-name.yaml"
        for flags, error in [
            ((), "got number, want string"),
            (("--skip-schema-validation",), PLUGIN_LIST + "[0].name must be a non-blank string"),
        ]:
            with self.subTest(flags=flags):
                result = render("--values", str(fixture), *flags)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)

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
