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
"""Check extraContainers expansion and byte compatibility with each Helm CLI."""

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
        current = b'{{- include "apisix.extraContainers" . | nindent 8 }}'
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

    def test_default_manifests_are_unchanged_except_random_secrets(self):
        self.assertEqual(
            self.normalize_generated_secrets(self.render()),
            self.normalize_generated_secrets(self.render(baseline=True)),
        )

    def test_static_containers_are_byte_identical(self):
        fixture = self.chart / "tests/extra-containers/static.yaml"
        values = yaml.safe_load(fixture.read_text(encoding="utf-8"))
        # Fix generated credentials so the entire render is deterministic.
        values["etcd"] = {"auth": {"token": {"privateKey": {"existingSecret": "test-etcd-jwt"}}}}
        values["apisix"] = {"admin": {"credentials": {
            "admin": "StaticContainerAdminKey12345",
            "viewer": "StaticContainerViewerKey12345",
        }}}
        self.assertEqual(self.render(values), self.render(values, baseline=True))

    def test_templates_with_the_real_helm_cli(self):
        fixture = self.chart / "tests/extra-containers/templated.yaml"
        values = yaml.safe_load(fixture.read_text(encoding="utf-8"))
        for kind in ("Deployment", "DaemonSet"):
            with self.subTest(kind=kind):
                workload = yaml.safe_load(self.render(
                    {**values, "useDaemonSet": kind == "DaemonSet"}, workload_only=True,
                ))
                self.assertEqual(workload["kind"], kind)
                sidecars = workload["spec"]["template"]["spec"]["containers"][1:]
                self.assertEqual(sidecars, [{
                    "name": "log-shipper",
                    "image": "example.com/shipper:1.2.3",
                    "env": [
                        {"name": "RELEASE", "value": "sidecars"},
                        {"name": "FULLNAME", "value": workload["metadata"]["name"]},
                        {"name": "NAMESPACE", "value": "sidecar-tests"},
                    ],
                    "args": ['echo "sidecars"\necho "1.2.3"\n'],
                }])

    def test_templated_port_types(self):
        fixture = self.chart / "tests/extra-containers/ports.yaml"
        values = yaml.safe_load(fixture.read_text(encoding="utf-8"))
        for daemon_set in (False, True):
            with self.subTest(daemon_set=daemon_set):
                workload = yaml.safe_load(self.render(
                    {**values, "useDaemonSet": daemon_set}, workload_only=True,
                ))
                sidecar = workload["spec"]["template"]["spec"]["containers"][1]
                self.assertEqual(sidecar["ports"], [
                    {"name": "metrics", "containerPort": 18080, "hostPort": 18080},
                ])
                self.assertEqual(sidecar["env"][0]["value"], "18080")
                self.assertEqual(sidecar["args"], ["18080"])

    def test_escaped_expressions_with_the_real_helm_cli(self):
        fixture = self.chart / "tests/extra-containers/escaped.yaml"
        values = yaml.safe_load(fixture.read_text(encoding="utf-8"))
        workload = yaml.safe_load(self.render(values, workload_only=True))
        container = workload["spec"]["template"]["spec"]["containers"][1]
        self.assertEqual(container["command"], ["sh", "-c"])
        self.assertEqual(container["args"], ["{{ ... }}", "{{ .Values.keepThisLiteral }}"])

    def test_templated_string_contents_with_the_real_helm_cli(self):
        fixture = self.chart / "tests/extra-containers/message.yaml"
        values = yaml.safe_load(fixture.read_text(encoding="utf-8"))
        for message in ("today's backup", "first line\nsecond line\n", "00123", "null", ""):
            with self.subTest(message=message):
                workload = yaml.safe_load(self.render({**values, "sidecarMessage": message}, workload_only=True))
                container = workload["spec"]["template"]["spec"]["containers"][1]
                self.assertEqual(container["env"], [{"name": "MESSAGE", "value": message}])
                self.assertEqual(container["args"], [message])


if __name__ == "__main__":
    unittest.main(verbosity=2)
