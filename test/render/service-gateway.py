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
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

CHART = Path(__file__).resolve().parents[2] / "charts/apisix"
PORT_NAMES = ["apisix-gateway", "apisix-gateway-tls", "apisix-gateway-pp", "apisix-gateway-pp-tls"]
FIXED_PORTS = [30080, 30443, 30081, 30444]


class GatewayServiceTest(unittest.TestCase):
    def render(self, service_type="NodePort", cluster_ip=None, node_ports=None,
               error=None, defaults=False):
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
            command = [os.environ.get("HELM_BIN", "helm"), "template",
                       "service-test", str(CHART), "--show-only",
                       "templates/service-gateway.yaml"]
            if not defaults:
                path.write_text(yaml.safe_dump(values))
                command.extend(["-f", str(path)])
            result = subprocess.run(
                command,
                capture_output=True, text=True,
            )
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.service = yaml.safe_load(result.stdout)
        return self.service["spec"]

    def test_chart_defaults(self):
        spec = self.render(defaults=True)
        self.assertEqual(spec["type"], "NodePort")
        self.assertEqual(spec["externalTrafficPolicy"], "Cluster")
        self.assertNotIn("clusterIP", spec)
        self.assertEqual([p["name"] for p in spec["ports"]], ["apisix-gateway"])
        self.assertTrue(all("nodePort" not in p for p in spec["ports"]))

    def test_cluster_ip(self):
        for service_type in ("ClusterIP", "NodePort", "LoadBalancer"):
            for ip in (None, "", "   ", "10.96.0.50", " 10.96.0.50 ", "fd00::50"):
                with self.subTest(service_type=service_type, ip=ip):
                    spec = self.render(service_type, ip)
                    self.assertEqual(spec["type"], service_type)
                    normalized = ip.strip() if isinstance(ip, str) else None
                    self.assertEqual("clusterIP" in spec, bool(normalized))
                    self.assertEqual(spec.get("clusterIP"), normalized or None)

    def test_cluster_ip_rejects_non_strings(self):
        for ip in (123, False):
            with self.subTest(ip=ip):
                self.render(cluster_ip=ip, error="service.clusterIP must be a string")

    def test_external_name_rejects_cluster_ip(self):
        for ip in ("10.96.0.50", " None ", "none"):
            with self.subTest(ip=ip):
                self.render("ExternalName", ip,
                            error="service.clusterIP cannot be set for ExternalName")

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
        for ip in ("None", " None ", "none"):
            with self.subTest(ip=ip):
                self.assertEqual(self.render("ClusterIP", ip).get("clusterIP"), "None")
                for service_type in ("NodePort", "LoadBalancer"):
                    self.render(service_type, ip, error="service.clusterIP cannot be None")

    def test_string_node_ports(self):
        for service_type in ("NodePort", "LoadBalancer"):
            for supplied, expected in (
                ([str(port) for port in FIXED_PORTS], dict(zip(PORT_NAMES, FIXED_PORTS))),
                ([" 030080 ", " 30443 ", " 30081 ", "30444"], dict(zip(PORT_NAMES, FIXED_PORTS))),
                (["0", "   ", 0, ""], {}),
            ):
                with self.subTest(service_type=service_type, supplied=supplied):
                    spec = self.render(service_type, node_ports=supplied)
                    actual = {p["name"]: p["nodePort"] for p in spec["ports"] if "nodePort" in p}
                    self.assertEqual(actual, expected)
                    self.assertTrue(all(type(value) is int for value in actual.values()))

    def test_invalid_node_ports(self):
        for service_type in ("NodePort", "LoadBalancer", "ClusterIP"):
            for index, name in enumerate(PORT_NAMES):
                with self.subTest(service_type=service_type, port=name):
                    requested = [None] * 4
                    requested[index] = "abc"
                    self.render(service_type, node_ports=requested, error="must be an integer")

    def kubectl(self, args, service=None):
        result = subprocess.run(
            ["kubectl", *args], input=yaml.safe_dump(service) if service else None,
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @unittest.skipUnless(os.environ.get("KUBE_SERVICE_TEST") == "1", "requires a test cluster")
    def test_kubernetes_service(self):
        for service_type in ("ClusterIP", "NodePort", "LoadBalancer"):
            with self.subTest(service_type=service_type):
                self.render(service_type, " 10.96.0.250 ", [str(p) for p in FIXED_PORTS])
                service = self.service
                created = json.loads(self.kubectl(
                    ["create", "--save-config", "-f", "-", "-o", "json"], service,
                ))
                try:
                    service["metadata"]["annotations"] = {"service-regression": "updated"}
                    updated = json.loads(self.kubectl(["apply", "-f", "-", "-o", "json"], service))
                    for result in (created, updated):
                        self.assertEqual(result["spec"]["clusterIP"], "10.96.0.250")
                        actual = {p["name"]: p["nodePort"] for p in result["spec"]["ports"] if "nodePort" in p}
                        expected = {} if service_type == "ClusterIP" else dict(zip(PORT_NAMES, FIXED_PORTS))
                        self.assertEqual(actual, expected)
                    self.assertEqual(updated["metadata"]["annotations"]["service-regression"], "updated")
                finally:
                    self.kubectl(["delete", "service", created["metadata"]["name"],
                                  "-n", created["metadata"]["namespace"], "--wait=true"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
