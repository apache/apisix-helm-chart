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
# Run after `helm dependency build charts/apisix`. Requires PyYAML and kustomize.
# HELM_BIN and KUSTOMIZE_BIN select the binaries, as in gatewayproxy-name.py.
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


def cases():
    # No values file or inline overrides for this case: exercise real defaults.
    yield "defaults", {}
    yield "trusted-addresses-unset", {"apisix": {"trustedAddresses": None}}
    for role in ("traditional", "control_plane", "data_plane"):
        for etcd in (True, False):
            for trusted in ("default", "explicit", "empty"):
                values = {
                    "apisix": {"deployment": {"role": role}},
                    "etcd": {"enabled": etcd},
                }
                if trusted != "default":
                    values["apisix"]["trustedAddresses"] = (
                        ["10.0.0.0/8", "192.168.0.0/16"] if trusted == "explicit" else []
                    )
                yield f"{role}-etcd-{etcd}-trusted-{trusted}", values
    yield "standalone", {
        "apisix": {"deployment": {"mode": "standalone"}},
        "etcd": {"enabled": False},
    }
    yield "traditional-yaml", {
        "apisix": {"deployment": {"role_traditional": {"config_provider": "yaml"}}},
        "etcd": {"enabled": False},
    }
    yield "full-custom-config", {
        "apisix": {"fullCustomConfig": {
            "enabled": True,
            "config": {"apisix": {"node_listen": [9080]},
                       "nginx_config": {"main_configuration_snippet": "env EXAMPLE;\nenv OTHER;\n"},
                       "deployment": {"role": "data_plane",
                                      "role_data_plane": {"config_provider": "yaml"}}},
        }},
        "etcd": {"enabled": False},
    }
    yield "optional-sections", {
        "apisix": {
            "dns": {"resolvers": ["1.1.1.1", "8.8.8.8"]},
            "plugins": ["proxy-rewrite", "prometheus"],
            "stream_plugins": ["ip-restriction"],
            "prometheus": {"enabled": True},
            "discovery": {"enabled": True, "registry": {"dns": {}, "consul": {
                "servers": ["http://consul:8500"]}}},
            "vault": {"enabled": True, "host": "http://vault:8200",
                      "timeout": 10, "token": "test-token", "prefix": "apisix"},
            "extPlugin": {"enabled": True, "cmd": ["/usr/local/bin/runner"]},
            "nginx": {"configurationSnippet": {"main": "env EXAMPLE;\nenv OTHER;\n"}},
        },
        "service": {"stream": {"enabled": True, "tcp": [9100], "udp": [9200]}},
    }


def config_node(manifests):
    configs = []
    for document in yaml.compose_all(manifests):
        if not isinstance(document, yaml.MappingNode):
            continue
        fields = {key.value: value for key, value in document.value}
        if fields["kind"].value != "ConfigMap" or "data" not in fields:
            continue
        data = {key.value: value for key, value in fields["data"].value}
        if "config.yaml" in data:
            configs.append(data["config.yaml"])
    if len(configs) != 1:
        raise AssertionError(f"Expected one APISIX config.yaml, found {len(configs)}")
    return configs[0]


class ConfigMapWhitespaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rendered = []
        chart = Path(__file__).resolve().parents[2] / "charts/apisix"
        helm = os.environ.get("HELM_BIN", "helm")
        kustomize = os.environ.get("KUSTOMIZE_BIN", "kustomize")
        version = subprocess.run([helm, "version", "--short"], check=True,
                                 capture_output=True, text=True, encoding="utf-8").stdout.strip()
        cls.helm_major = int(version.lstrip("v").split(".")[0])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # Keep dependencies local; kustomize must inflate this checkout's chart.
            shutil.copytree(chart, root / "charts/apisix")
            for name, values in cases():
                command = [helm, "template", "whitespace-test", str(chart)]
                helm_chart = {"name": "apisix", "releaseName": "whitespace-test"}
                if values:
                    values_file = root / "overrides.yaml"
                    values_file.write_text(yaml.safe_dump(values), encoding="utf-8")
                    command.extend(["--values", str(values_file)])
                    helm_chart["valuesFile"] = "overrides.yaml"
                (root / "kustomization.yaml").write_text(yaml.safe_dump({
                    "apiVersion": "kustomize.config.k8s.io/v1beta1",
                    "kind": "Kustomization",
                    "helmGlobals": {"chartHome": "charts"},
                    "helmCharts": [helm_chart],
                }), encoding="utf-8")
                outputs = []
                for args in (command, [kustomize, "build", "--enable-helm",
                                       "--helm-command", helm, str(root)]):
                    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
                    if result.returncode:
                        raise AssertionError(f"{name}: {args}\n{result.stderr}")
                    outputs.append(result.stdout)
                cls.rendered.append((name, *outputs))

    def test_no_trailing_whitespace(self):
        for name, helm_output, _ in self.rendered:
            with self.subTest(case=name):
                config = config_node(helm_output).value
                bad_lines = [(number, repr(line))
                             for number, line in enumerate(config.splitlines(), 1)
                             if line != line.rstrip(" \t")]
                self.assertEqual(bad_lines, [], f"{name}: trailing whitespace: {bad_lines}")

    def test_kustomize_uses_literal_block(self):
        for name, _, kustomize_output in self.rendered:
            with self.subTest(case=name):
                self.assertEqual(config_node(kustomize_output).style, "|",
                                 f"{name}: config.yaml should remain a readable literal block")

    def test_kustomize_preserves_configuration(self):
        for name, helm_output, kustomize_output in self.rendered:
            with self.subTest(case=name):
                self.assertEqual(yaml.safe_load(config_node(helm_output).value),
                                 yaml.safe_load(config_node(kustomize_output).value))

    def test_full_custom_multiline_string_matches_baseline(self):
        # Recorded from unmodified master aed8d20289f7 using each Helm major.
        # Helm 3 trims the original indented EOF line; Helm 4 retains it.
        baseline = {
            3: "env EXAMPLE;\nenv OTHER;",
            4: "env EXAMPLE;\nenv OTHER;\n",
        }
        expected = baseline.get(self.helm_major, baseline[4])
        helm_output, kustomize_output = next(
            (helm, kustomize) for name, helm, kustomize in self.rendered
            if name == "full-custom-config"
        )
        for tool, output in (("helm", helm_output), ("kustomize", kustomize_output)):
            with self.subTest(tool=tool):
                config = yaml.safe_load(config_node(output).value)
                self.assertEqual(config["nginx_config"]["main_configuration_snippet"], expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
