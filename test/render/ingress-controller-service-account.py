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
import io
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "charts/apisix-ingress-controller"
HELM = os.environ.get("HELM_BIN", os.environ.get("HELM", "helm"))
RELEASE = "service-account-test"
NAMESPACE = "ingress-test"


def stable_default_manifest(rendered):
    # Defaults generate new webhook TLS certificates on every render. Compare
    # every other byte, including resource ordering, comments and whitespace.
    documents = rendered.split("---\n")
    for index, document in enumerate(documents):
        if document.startswith("# Source: apisix-ingress-controller/templates/webhook.yaml\n"):
            documents[index] = re.sub(
                r"(?m)^( +(?:tls\.crt|tls\.key|ca\.crt|caBundle): )[A-Za-z0-9+/=]+$",
                r"\1<generated-certificate>", document,
            )
    return "---\n".join(documents)


class ServiceAccountTest(unittest.TestCase):
    @staticmethod
    def template(chart, *arguments):
        return subprocess.run(
            [HELM, "template", RELEASE, str(chart), "--namespace", NAMESPACE,
             *arguments],
            capture_output=True, text=True,
        )

    @classmethod
    def setUpClass(cls):
        # Render the actual base chart with its original values, not overrides
        # that could conceal a change to the defaults or other resources.
        archive = subprocess.run(
            ["git", "archive", os.environ.get("BASE_REF", "origin/master"),
             "charts/apisix-ingress-controller"],
            cwd=ROOT, capture_output=True, check=True,
        )
        with tempfile.TemporaryDirectory() as directory:
            with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as chart_archive:
                chart_archive.extractall(directory, filter="data")
            result = cls.template(Path(directory) / "charts/apisix-ingress-controller")
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.baseline = result.stdout
        cls.baseline_docs = list(yaml.safe_load_all(cls.baseline))

    def render(self, values=None):
        with tempfile.TemporaryDirectory() as directory:
            arguments = []
            if values is not None:
                values_file = Path(directory) / "values.yaml"
                values_file.write_text(yaml.safe_dump(values), encoding="utf-8")
                arguments = ["--values", str(values_file)]
            result = self.template(CHART, *arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout, [doc for doc in yaml.safe_load_all(result.stdout) if doc]

    def assert_usage(self, docs, name, create, annotations=None):
        accounts = [doc for doc in docs if doc["kind"] == "ServiceAccount"]
        self.assertEqual(len(accounts), int(create))
        if create:
            self.assertEqual(accounts[0]["metadata"]["name"], name)
            self.assertEqual(accounts[0]["metadata"]["namespace"], NAMESPACE)
            self.assertEqual(accounts[0]["metadata"].get("annotations", {}),
                             annotations or {})

        deployments = [doc for doc in docs if doc["kind"] == "Deployment"]
        self.assertEqual(len(deployments), 1)
        self.assertEqual(deployments[0]["spec"]["template"]["spec"]["serviceAccountName"],
                         name)

        bindings = [doc for doc in docs if doc["kind"] in ("ClusterRoleBinding", "RoleBinding")]
        self.assertEqual(
            {doc["metadata"]["name"] for doc in bindings},
            {RELEASE + "-apisix-ingress-" + suffix for suffix in (
                "manager-rolebinding", "metrics-auth-rolebinding", "leader-election-rolebinding",
            )},
        )
        self.assertEqual(len(bindings), 3)
        for binding in bindings:
            self.assertEqual(binding["subjects"], [
                {"kind": "ServiceAccount", "name": name, "namespace": NAMESPACE},
            ])

        for kind in ("ClusterRole", "Role", "ClusterRoleBinding", "RoleBinding"):
            original = {doc["metadata"]["name"]: doc for doc in self.baseline_docs
                        if doc and doc["kind"] == kind}
            current = {doc["metadata"]["name"]: doc for doc in docs if doc["kind"] == kind}
            self.assertEqual(current.keys(), original.keys())
            for resource_name, doc in current.items():
                with self.subTest(kind=kind, resource=resource_name):
                    if kind in ("ClusterRole", "Role"):
                        self.assertEqual(doc, original[resource_name])
                    else:
                        self.assertEqual(doc["metadata"], original[resource_name]["metadata"])
                        self.assertEqual(doc["roleRef"], original[resource_name]["roleRef"])

    def test_defaults_match_master(self):
        rendered, docs = self.render()
        self.assertEqual(stable_default_manifest(rendered),
                         stable_default_manifest(self.baseline))
        self.assert_usage(docs, RELEASE, True)

    def test_custom_account_with_annotations(self):
        annotations = {"example.com/identity": "controller", "example.com/number": "123"}
        _, docs = self.render({"serviceAccount": {
            "create": True, "name": "custom-sa", "annotations": annotations,
        }})
        self.assert_usage(docs, "custom-sa", True, annotations)

    def test_existing_account(self):
        _, docs = self.render({"serviceAccount": {"create": False, "name": "existing-sa"}})
        self.assert_usage(docs, "existing-sa", False)

    def test_blank_names(self):
        for create in (True, False):
            for account in ({}, {"name": ""}, {"name": "   "}, {"name": None}):
                with self.subTest(create=create, account=account):
                    _, docs = self.render({"serviceAccount": {"create": create, **account}})
                    self.assert_usage(docs, RELEASE if create else "default", create)

    def test_trimmed_names(self):
        for create in (True, False):
            with self.subTest(create=create):
                _, docs = self.render({"serviceAccount": {
                    "create": create, "name": "  custom-sa  ",
                }})
                self.assert_usage(docs, "custom-sa", create)

    def test_fullname_override_preserves_release_account(self):
        _, docs = self.render({"fullnameOverride": "different-controller-name"})
        self.assert_usage(docs, RELEASE, True)

    def test_yaml_scalar_names_remain_strings(self):
        for create in (True, False):
            for name in ("123", "true", "false", "null", "yes", "on", "2.5"):
                with self.subTest(create=create, name=name):
                    _, docs = self.render({"serviceAccount": {"create": create, "name": name}})
                    self.assert_usage(docs, name, create)
                    result = self.template(CHART, "--set-string", "serviceAccount.name=" + name,
                                           "--set", "serviceAccount.create=" + str(create).lower())
                    self.assertEqual(result.returncode, 0, result.stderr)
                    docs = [doc for doc in yaml.safe_load_all(result.stdout) if doc]
                    self.assert_usage(docs, name, create)

    def test_non_string_names_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            values_file = Path(directory) / "values.yaml"
            for create in (True, False):
                for name in (123, 0, True, False, [], {}, ["custom-sa"], {"name": "custom-sa"}):
                    with self.subTest(create=create, name=name):
                        values_file.write_text(yaml.safe_dump({"serviceAccount": {
                            "create": create, "name": name,
                        }}), encoding="utf-8")
                        result = self.template(CHART, "--values", str(values_file))
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn("serviceAccount.name must be a string", result.stderr)

    def test_set_non_string_name_fails(self):
        for create in ("true", "false"):
            with self.subTest(create=create):
                result = self.template(CHART, "--set", "serviceAccount.name=123",
                                       "--set", "serviceAccount.create=" + create)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("serviceAccount.name must be a string", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
