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
    def render(self, apisix, extra=None, chart=CHART):
        values = {"etcd": {"enabled": False}, "apisix": apisix, **(extra or {})}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "values.yaml"
            path.write_text(yaml.safe_dump(values))
            result = subprocess.run(
                [os.environ.get("HELM_BIN", "helm"), "template", "config-test", str(chart), "-f", str(path)],
                capture_output=True, text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        docs = list(yaml.safe_load_all(result.stdout))
        config = next(doc["data"]["config.yaml"] for doc in docs
                      if doc["kind"] == "ConfigMap" and "config.yaml" in doc["data"])
        pod = next(doc["spec"]["template"]["spec"] for doc in docs if doc["kind"] == "Deployment")
        return yaml.safe_load(config), pod

    def test_healthcheck(self):
        for values, expected in (({}, None), ({"disableUpstreamHealthcheck": None}, None),
                                 ({"disableUpstreamHealthcheck": True}, True),
                                 ({"disableUpstreamHealthcheck": False}, False)):
            with self.subTest(values=values):
                config, _ = self.render(values)
                self.assertEqual(KEY in config["apisix"], expected is not None)
                self.assertIs(config["apisix"].get(KEY), expected)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
