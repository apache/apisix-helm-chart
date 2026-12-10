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
"""Check gateway Service creation and updates against the kind API server."""

import json
import os
from pathlib import Path
import subprocess
import unittest


CHART = Path(__file__).resolve().parents[2] / "charts/apisix"
FIXED_PORTS = {
    "apisix-gateway": 30080,
    "apisix-gateway-tls": 30443,
    "apisix-gateway-pp": 30081,
    "apisix-gateway-pp-tls": 30444,
}


def render(values):
    return subprocess.run(
        [os.environ.get("HELM", "helm"), "template", "service-test", str(CHART),
         "--show-only", "templates/service-gateway.yaml", "-f", "-"],
        input=json.dumps(values), stdout=subprocess.PIPE, text=True, check=True,
    ).stdout


def kubectl(*args, manifest=None):
    return subprocess.run(
        ["kubectl", *args], input=manifest, stdout=subprocess.PIPE, text=True, check=True,
    ).stdout


class GatewayServiceTest(unittest.TestCase):
    def test_create_and_update(self):
        for service_type in ("ClusterIP", "NodePort", "LoadBalancer"):
            with self.subTest(service_type=service_type):
                values = {
                    "etcd": {"enabled": False},
                    "service": {
                        "type": service_type, "clusterIP": " 10.96.0.250 ",
                        "http": {"nodePort": "30080"}, "tls": {"nodePort": "30443"},
                    },
                    "apisix": {
                        "ssl": {"enabled": True},
                        "proxyProtocol": {
                            "listenHttpPort": 9081, "listenHttpNodePort": "30081",
                            "listenHttpsPort": 9444, "listenHttpsNodePort": "30444",
                        },
                    },
                }
                created = json.loads(kubectl("create", "--save-config", "-f", "-", "-o", "json",
                                             manifest=render(values)))
                try:
                    values["service"]["annotations"] = {"service-regression": "updated"}
                    updated = json.loads(kubectl("apply", "-f", "-", "-o", "json",
                                                 manifest=render(values)))
                    for result in (created, updated):
                        spec = result["spec"]
                        self.assertEqual(spec["type"], service_type)
                        self.assertEqual(spec["clusterIP"], "10.96.0.250")
                        self.assertEqual({p["name"] for p in spec["ports"]}, FIXED_PORTS.keys())
                        actual = {p["name"]: p["nodePort"] for p in spec["ports"] if "nodePort" in p}
                        self.assertEqual(actual, {} if service_type == "ClusterIP" else FIXED_PORTS)
                    self.assertEqual(updated["metadata"]["annotations"]["service-regression"], "updated")
                finally:
                    metadata = created["metadata"]
                    kubectl("delete", "service", metadata["name"], "-n", metadata["namespace"], "--wait=true")


if __name__ == "__main__":
    unittest.main(verbosity=2)
