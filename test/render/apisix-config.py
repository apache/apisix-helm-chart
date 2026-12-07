#!/usr/bin/env python3
#
# Licensed to the Apache Software Foundation (ASF) under one or more
# contributor license agreements.  See the NOTICE file distributed with
# this work for additional information regarding copyright ownership.
# The ASF licenses this file to You under the Apache License, Version 2.0
# (the "License"); you may not use this file except in compliance with
# the License.  You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

CHART = Path(__file__).resolve().parents[2] / "charts/apisix"
KEY = "disable_upstream_healthcheck"


class ApisixConfigTest(unittest.TestCase):
    def render(self, apisix=None, extra=None, chart=CHART, defaults=False, error=None):
        with tempfile.TemporaryDirectory() as directory:
            command = [os.environ.get("HELM_BIN", "helm"), "template", "config-test", str(chart)]
            if not defaults:
                values = {"etcd": {"enabled": False}, "apisix": apisix or {}, **(extra or {})}
                path = Path(directory) / "values.yaml"
                path.write_text(yaml.safe_dump(values))
                command.extend(["-f", str(path)])
            result = subprocess.run(command, capture_output=True, text=True)
        if error:
            self.assertNotEqual(result.returncode, 0, "invalid values unexpectedly rendered")
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        docs = list(yaml.safe_load_all(result.stdout))
        config = next(doc["data"]["config.yaml"] for doc in docs
                      if doc["kind"] == "ConfigMap" and "config.yaml" in doc["data"])
        pod = next(doc["spec"]["template"]["spec"] for doc in docs if doc["kind"] == "Deployment")
        return yaml.safe_load(config), pod

    def test_chart_defaults(self):
        config, pod = self.render(defaults=True)
        self.assertNotIn(KEY, config["apisix"])
        self.assertFalse(any(v["name"].startswith("plugin-") for v in pod["volumes"]))

    def test_healthcheck(self):
        for values, expected in (({}, None), ({"disableUpstreamHealthcheck": None}, None),
                                 ({"disableUpstreamHealthcheck": True}, True),
                                 ({"disableUpstreamHealthcheck": False}, False)):
            with self.subTest(values=values):
                config, _ = self.render(values)
                self.assertEqual(KEY in config["apisix"], expected is not None)
                self.assertIs(config["apisix"].get(KEY), expected)

    def test_invalid_healthcheck(self):
        for value in ("true", "", "   ", 123):
            with self.subTest(value=value):
                self.render({"disableUpstreamHealthcheck": value},
                            error="apisix.disableUpstreamHealthcheck must be a boolean")

    def test_reused_values(self):
        with tempfile.TemporaryDirectory() as directory:
            chart = Path(directory) / "apisix"
            shutil.copytree(CHART, chart)
            path = chart / "values.yaml"
            values = yaml.safe_load(path.read_text())
            values["apisix"].pop("disableUpstreamHealthcheck", None)
            path.write_text(yaml.safe_dump(values))
            config, _ = self.render({}, chart=chart)
            self.assertNotIn(KEY, config["apisix"])

    def test_full_custom_config(self):
        config, _ = self.render({"disableUpstreamHealthcheck": True, "fullCustomConfig": {
            "enabled": True, "config": {"apisix": {KEY: False}},
        }})
        self.assertIs(config["apisix"][KEY], False)

    def test_plugin_configmaps(self):
        mount = {"key": "plugin.lua", "path": "/opt/custom/apisix/plugins/mounted-plugin.lua"}
        volume = {"name": "extra-code", "configMap": {"name": "extra-code"}}
        extra_mount = {"name": "extra-code", "mountPath": "/opt/extra", "readOnly": True}
        for fields in ({}, {"configMap": None}, {"configMap": {}},
                       {"configMap": {"name": ""}}, {"configMap": {"name": None}},
                       {"configMap": {"name": "   ", "mounts": [mount]}}):
            with self.subTest(fields=fields):
                config, pod = self.render({"plugins": ["proxy-rewrite"], "customPlugins": {
                    "enabled": True, "luaPath": "/opt/custom/?.lua", "plugins": [
                        {"name": "image-plugin", "attrs": {"enabled": True}, **fields},
                        {"name": "mounted-plugin", "configMap": {"name": "code", "mounts": [mount]}},
                    ],
                }}, {"extraVolumes": [volume], "extraVolumeMounts": [extra_mount]})
                mounts = next(c["volumeMounts"] for c in pod["containers"] if c["name"] == "apisix")
                self.assertEqual(config["apisix"]["extra_lua_path"], "/opt/custom/?.lua;")
                self.assertEqual(config["plugins"], ["proxy-rewrite", "image-plugin", "mounted-plugin"])
                self.assertEqual(config["plugin_attr"]["image-plugin"], {"enabled": True})
                self.assertEqual([v for v in pod["volumes"] if v["name"].startswith("plugin-")],
                                 [{"name": "plugin-code", "configMap": {"name": "code"}}])
                self.assertEqual([m for m in mounts if m["name"].startswith("plugin-")],
                                 [{"name": "plugin-code", "mountPath": mount["path"], "subPath": mount["key"]}])
                self.assertIn(volume, pod["volumes"])
                self.assertIn(extra_mount, mounts)

    def test_invalid_plugin_configmaps(self):
        for value, error in (
            ("bad", "configMap must be an object"),
            (False, "configMap must be an object"),
            (True, "configMap must be an object"),
            ([], "configMap must be an object"),
            ({"name": 123}, "configMap.name must be a string"),
            ({"name": False}, "configMap.name must be a string"),
        ):
            with self.subTest(configMap=value):
                self.render({"customPlugins": {"enabled": True, "plugins": [
                    {"name": "image-plugin", "configMap": value},
                ]}}, error=error)

    def test_trimmed_plugin_configmap_names(self):
        mount = {"key": "plugin.lua", "path": "/opt/custom/plugin.lua"}
        for supplied, expected in ((" code ", "code"), ("123", "123")):
            with self.subTest(name=supplied):
                _, pod = self.render({"customPlugins": {"enabled": True, "plugins": [
                    {"name": "mounted-plugin", "configMap": {"name": supplied, "mounts": [mount]}},
                ]}})
                self.assertEqual([v for v in pod["volumes"] if v["name"].startswith("plugin-")],
                                 [{"name": "plugin-" + expected, "configMap": {"name": expected}}])
                mounts = next(c["volumeMounts"] for c in pod["containers"] if c["name"] == "apisix")
                self.assertEqual([m for m in mounts if m["name"].startswith("plugin-")],
                                 [{"name": "plugin-" + expected,
                                   "mountPath": mount["path"], "subPath": mount["key"]}])


if __name__ == "__main__":
    unittest.main(verbosity=2)
