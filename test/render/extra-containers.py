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
"""Run after helm dependency build charts/apisix; set HELM to select Helm."""

import base64
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


class ExtraContainersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chart = Path(__file__).resolve().parents[2] / "charts/apisix"
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.baseline = Path(cls.directory.name) / "apisix"
        shutil.copytree(cls.chart, cls.baseline)
        # Preserve the pre-tpl renderer without storing a second chart or
        # depending on Git history being available in CI's shallow checkout.
        deployment = cls.baseline / "templates/deployment.yaml"
        source = deployment.read_bytes()
        original = b"{{- toYaml .Values.extraContainers | nindent 8 }}"
        current = b"{{- tpl (toYaml .Values.extraContainers) . | nindent 8 }}"
        if source.count(original) + source.count(current) != 1:
            raise AssertionError("Expected exactly one recognized extraContainers renderer")
        deployment.write_bytes(source.replace(current, original))

    def render(self, values=None, *, baseline=False, workload_only=False):
        command = [
            os.environ.get("HELM", os.environ.get("HELM_BIN", "helm")),
            "template", "sidecars", str(self.baseline if baseline else self.chart),
            "--namespace", "sidecar-tests",
        ]
        if workload_only:
            command += ["--show-only", "templates/deployment.yaml"]
        with tempfile.TemporaryDirectory() as directory:
            if values is not None:
                values_file = Path(directory) / "values.yaml"
                values_file.write_text(yaml.safe_dump(values), encoding="utf-8")
                command += ["--values", str(values_file)]
            result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        return result.stdout

    def workload(self, output):
        workloads = [doc for doc in yaml.safe_load_all(output)
                     if doc and doc.get("kind") in ("Deployment", "DaemonSet")
                     and doc["metadata"]["name"] == "sidecars-apisix"]
        self.assertEqual(len(workloads), 1)
        return workloads[0]

    def normalize_generated_secrets(self, output):
        # Untouched defaults generate Admin keys and an etcd JWT private key.
        # Compare every byte except those values and the JWT Secret's checksums.
        docs = [doc for doc in yaml.safe_load_all(output) if doc]
        secrets = {doc["metadata"]["name"]: doc["data"] for doc in docs
                   if doc.get("kind") == "Secret"}
        admin = secrets["sidecars-apisix-admin-credentials"]
        self.assertEqual(set(admin), {"admin", "viewer"})
        for role, encoded in admin.items():
            self.assertEqual(len(base64.b64decode(encoded, validate=True)), 32)
            self.assertEqual(output.count(encoded.encode()), 1)
            output = output.replace(encoded.encode(), f"GENERATED_{role}".encode())
        jwt = secrets["sidecars-etcd-jwt-token"]
        self.assertEqual(set(jwt), {"jwt-token.pem"})
        encoded = jwt["jwt-token.pem"]
        self.assertIn(b"PRIVATE KEY-----", base64.b64decode(encoded, validate=True))
        self.assertEqual(output.count(encoded.encode()), 1)
        output = output.replace(encoded.encode(), b"GENERATED_JWT_KEY")
        checksums = {doc["spec"]["template"]["metadata"]["annotations"]["checksum/token-secret"]
                     for doc in docs if doc.get("kind") in ("StatefulSet", "Job")}
        self.assertEqual(len(checksums), 2)
        for checksum in checksums:
            self.assertEqual(len(checksum), 64)
            self.assertEqual(output.count(checksum.encode()), 1)
            output = output.replace(checksum.encode(), b"GENERATED_JWT_CHECKSUM")
        return output

    def test_default_workload_is_byte_identical(self):
        output = self.render(workload_only=True)
        self.assertEqual(output, self.render(baseline=True, workload_only=True))
        self.assertEqual(len(self.workload(output)["spec"]["template"]["spec"]["containers"]), 1)

    def test_default_manifests_are_unchanged_except_random_secrets(self):
        self.assertEqual(
            self.normalize_generated_secrets(self.render()),
            self.normalize_generated_secrets(self.render(baseline=True)),
        )

    def test_static_containers_are_byte_identical(self):
        containers = [{
            "name": "log-shipper",
            "image": "example.com/shipper:1.2.3",
            "command": ["sh", "-c"],
            "args": ["echo 'ready'\nexec tail -F /logs/access.log\n"],
            "env": [{"name": "STATIC_VALUE", "value": "00123"}],
            "volumeMounts": [{"name": "logs", "mountPath": "/logs", "readOnly": True}],
            "resources": {"requests": {"cpu": "10m", "memory": "16Mi"}},
        }, {"name": "metrics", "image": "example.com/metrics:4.5.6"}]
        values = {
            "etcd": {"auth": {"token": {"privateKey": {"existingSecret": "test-etcd-jwt"}}}},
            "apisix": {"admin": {"credentials": {
                "admin": "StaticContainerAdminKey12345",
                "viewer": "StaticContainerViewerKey12345",
            }}},
            "extraContainers": containers,
            "extraVolumes": [{"name": "logs", "emptyDir": {}}],
        }
        output = self.render(values)
        self.assertEqual(output, self.render(values, baseline=True))
        self.assertEqual(self.workload(output)["spec"]["template"]["spec"]["containers"][1:], containers)

    def test_templates_use_root_context(self):
        for daemonset in (False, True):
            with self.subTest(useDaemonSet=daemonset):
                values = {
                    "useDaemonSet": daemonset,
                    "sidecarImage": {"repository": "example.com/shipper", "tag": "1.2.3"},
                    "extraContainers": [{
                        "name": "log-shipper",
                        "image": "{{ .Values.sidecarImage.repository }}:{{ .Values.sidecarImage.tag }}",
                        "env": [
                            {"name": "RELEASE", "value": "{{ .Release.Name }}"},
                            {"name": "FULLNAME", "value": '{{ include "apisix.fullname" . }}'},
                            {"name": "NAMESPACE", "value": "{{ .Release.Namespace }}"},
                        ],
                        "args": ['echo "{{ .Release.Name }}"\necho "{{ .Values.sidecarImage.tag }}"\n'],
                    }],
                }
                workload = self.workload(self.render(values))
                self.assertEqual(workload["kind"], "DaemonSet" if daemonset else "Deployment")
                self.assertEqual(workload["spec"]["template"]["spec"]["containers"][1:], [{
                    "name": "log-shipper", "image": "example.com/shipper:1.2.3",
                    "env": [
                        {"name": "RELEASE", "value": "sidecars"},
                        {"name": "FULLNAME", "value": workload["metadata"]["name"]},
                        {"name": "NAMESPACE", "value": "sidecar-tests"},
                    ],
                    "args": ['echo "sidecars"\necho "1.2.3"\n'],
                }])

    def test_escaped_literal_braces(self):
        values = {"extraContainers": [{
            "name": "literal", "image": "busybox:1.28",
            "command": ["sh", "-c"],
            "args": ['{{ "{{ ... }}" }}', '{{ "{{ .Values.keepThisLiteral }}" }}'],
        }]}
        container = self.workload(self.render(values))["spec"]["template"]["spec"]["containers"][1]
        self.assertEqual(container["command"], ["sh", "-c"])
        self.assertEqual(container["args"], ["{{ ... }}", "{{ .Values.keepThisLiteral }}"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
