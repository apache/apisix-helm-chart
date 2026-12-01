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
import subprocess
import tempfile
import unittest

import yaml

CHART = Path(__file__).resolve().parents[2] / "charts/apisix"
PORT_NAMES = ["apisix-gateway", "apisix-gateway-tls", "apisix-gateway-pp", "apisix-gateway-pp-tls"]


class GatewayServiceTest(unittest.TestCase):
    def render(self, service_type, cluster_ip=None, node_ports=None, error=None):
        http, tls, pp_http, pp_tls = node_ports or [None] * 4
        values = {"etcd": {"enabled": False}, "service": {
            "type": service_type, "clusterIP": cluster_ip,
            "http": {"nodePort": http}, "tls": {"nodePort": tls},
        }, "apisix": {"ssl": {"enabled": True}, "proxyProtocol": {
            "listenHttpPort": 9081, "listenHttpsPort": 9444,
            "listenHttpNodePort": pp_http, "listenHttpsNodePort": pp_tls,
        }}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "values.yaml"
            path.write_text(yaml.safe_dump(values))
            result = subprocess.run(
                [os.environ.get("HELM_BIN", "helm"), "template", "service-test", str(CHART),
                 "-f", str(path), "--show-only", "templates/service-gateway.yaml"],
                capture_output=True, text=True,
            )
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return yaml.safe_load(result.stdout)["spec"]

    def test_cluster_ip(self):
        for service_type in ("ClusterIP", "NodePort", "LoadBalancer"):
            for ip in (None, "", "10.96.0.50", "fd00::50"):
                with self.subTest(service_type=service_type, ip=ip):
                    spec = self.render(service_type, ip)
                    self.assertEqual(spec["type"], service_type)
                    self.assertEqual("clusterIP" in spec, bool(ip))
                    self.assertEqual(spec.get("clusterIP"), ip or None)

    def test_node_ports(self):
        for service_type in ("NodePort", "LoadBalancer", "ClusterIP"):
            for requested in ([30080, 30443, 30081, 30444], None, [None, "", 0, ""]):
                with self.subTest(service_type=service_type, ports=requested):
                    ports = {p["name"]: p for p in self.render(service_type, node_ports=requested)["ports"]}
                    for name, fixed in zip(PORT_NAMES, requested or [None] * 4):
                        expected = fixed if service_type != "ClusterIP" and fixed else None
                        self.assertEqual("nodePort" in ports[name], expected is not None)
                        self.assertEqual(ports[name].get("nodePort"), expected)

    def test_headless_service_type(self):
        self.assertEqual(self.render("ClusterIP", "None").get("clusterIP"), "None")
        for service_type in ("NodePort", "LoadBalancer"):
            with self.subTest(service_type=service_type):
                self.render(service_type, "None", error="service.clusterIP cannot be None")


if __name__ == "__main__":
    unittest.main(verbosity=2)
