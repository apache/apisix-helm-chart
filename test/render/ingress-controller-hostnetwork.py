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
"""Render tests for deployment.hostNetwork. Set HELM_BIN to select Helm."""

import os
from pathlib import Path
import subprocess
import unittest

import yaml


class UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in keys:
                raise ValueError(f"duplicate YAML key: {key}")
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


class IngressControllerHostNetworkTest(unittest.TestCase):
    def render(self, *args):
        chart = Path(__file__).resolve().parents[2] / "charts/apisix-ingress-controller"
        return subprocess.run(
            [os.environ.get("HELM_BIN", "helm"), "template", "hostnetwork-test",
             str(chart), *args],
            capture_output=True, text=True,
        )

    def pod_spec(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        docs = [doc for doc in yaml.load_all(result.stdout, Loader=UniqueKeyLoader) if doc]
        deployments = [doc for doc in docs if doc["kind"] == "Deployment"]
        self.assertEqual(len(deployments), 1)
        return deployments[0]["spec"]["template"]["spec"]

    def test_default_omits_host_network_and_dns_policy(self):
        spec = self.pod_spec(self.render())
        self.assertNotIn("hostNetwork", spec)
        self.assertNotIn("dnsPolicy", spec)

    def test_explicit_false_omits_host_network_and_dns_policy(self):
        spec = self.pod_spec(self.render("--set", "deployment.hostNetwork=false"))
        self.assertNotIn("hostNetwork", spec)
        self.assertNotIn("dnsPolicy", spec)

    def test_true_enables_host_network_with_cluster_dns(self):
        spec = self.pod_spec(self.render("--set", "deployment.hostNetwork=true"))
        self.assertIs(spec.get("hostNetwork"), True)
        self.assertEqual(spec.get("dnsPolicy"), "ClusterFirstWithHostNet")

    def test_non_boolean_values_are_rejected(self):
        cases = [
            ("--set-string", "invalid"),
            ("--set-string", "true"),
            ("--set-string", "false"),
            ("--set-string", "yes"),
            ("--set-string", ""),
            ("--set", "123"),
            ("--set", "0"),
            ("--set-json", "1.5"),
            ("--set-json", "[]"),
            ("--set-json", "{}"),
            ("--set-json", "null"),
        ]
        for flag, value in cases:
            with self.subTest(flag=flag, value=value):
                result = self.render(flag, f"deployment.hostNetwork={value}")
                self.assertNotEqual(result.returncode, 0, "non-boolean value rendered successfully")
                self.assertIn("deployment.hostNetwork must be a boolean", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
