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
# HELM_BIN and KUSTOMIZE_BIN select the binaries used for the comparison.
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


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
            # Use the same values files as the unit suite, in Helm override order.
            suite_file = chart / "tests/configmap-whitespace_test.yaml"
            suite = yaml.safe_load(suite_file.read_text(encoding="utf-8"))
            for case in suite["tests"]:
                name = case["it"]
                command = [helm, "template", "whitespace-test", str(chart)]
                helm_chart = {"name": "apisix", "releaseName": "whitespace-test"}
                fixtures = case.get("values", [])
                for fixture in fixtures:
                    command.extend(["--values", str(chart / "tests" / fixture)])
                if fixtures:
                    paths = ["charts/apisix/tests/" + f for f in fixtures]
                    helm_chart["valuesFile"] = paths[0]
                    helm_chart["additionalValuesFiles"] = paths[1:]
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
                    outputs.append(config_node(result.stdout))
                cls.rendered.append((name, *outputs))
                if "configmap-whitespace/full-custom-config.yaml" in fixtures:
                    cls.full_custom = outputs

    def test_kustomize_uses_literal_block(self):
        for name, _, kustomize_config in self.rendered:
            with self.subTest(case=name):
                self.assertEqual(kustomize_config.style, "|",
                                 f"{name}: config.yaml should remain a readable literal block")

    def test_kustomize_preserves_configuration(self):
        for name, helm_config, kustomize_config in self.rendered:
            with self.subTest(case=name):
                self.assertEqual(yaml.safe_load(helm_config.value),
                                 yaml.safe_load(kustomize_config.value))

    def test_full_custom_multiline_string_matches_baseline(self):
        # Recorded from unmodified master aed8d20289f7 using each Helm major.
        # Helm 3 trims the original indented EOF line; Helm 4 retains it.
        baseline = {
            3: "env EXAMPLE;\nenv OTHER;",
            4: "env EXAMPLE;\nenv OTHER;\n",
        }
        expected = baseline.get(self.helm_major, baseline[4])
        for tool, node in zip(("helm", "kustomize"), self.full_custom):
            with self.subTest(tool=tool):
                config = yaml.safe_load(node.value)
                self.assertEqual(config["nginx_config"]["main_configuration_snippet"], expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
