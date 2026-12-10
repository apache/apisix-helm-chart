#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check real Helm flag parsing and Kubernetes-style YAML scalar resolution."""

import os
from pathlib import Path
import subprocess
import unittest

import yaml


CHART = Path(__file__).resolve().parents[2] / "charts/apisix-ingress-controller"
HELM = os.environ.get("HELM_BIN", os.environ.get("HELM", "helm"))


class ServiceAccountFlagsTest(unittest.TestCase):
    def render(self, *flags):
        return subprocess.run(
            [HELM, "template", "service-account-test", str(CHART),
             "--namespace", "ingress-test", *flags],
            capture_output=True, text=True,
        )

    def test_string_flag_preserves_account_names(self):
        # PyYAML also resolves unquoted "yes" and "on" to booleans, as Kubernetes does.
        for create in ("true", "false"):
            for name in ("123", "true", "false", "null", "yes", "on", "2.5"):
                with self.subTest(create=create, name=name):
                    result = self.render("--set", f"serviceAccount.create={create}",
                                         "--set-string", f"serviceAccount.name={name}")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    docs = [doc for doc in yaml.safe_load_all(result.stdout) if doc]
                    accounts = [doc["metadata"]["name"] for doc in docs
                                if doc["kind"] == "ServiceAccount"]
                    pods = [doc["spec"]["template"]["spec"]["serviceAccountName"]
                            for doc in docs if doc["kind"] == "Deployment"]
                    bindings = [doc["subjects"] for doc in docs
                                if doc["kind"] in ("ClusterRoleBinding", "RoleBinding")]
                    self.assertEqual(accounts, [name] if create == "true" else [])
                    self.assertEqual(pods, [name])
                    subject = {"kind": "ServiceAccount", "name": name, "namespace": "ingress-test"}
                    self.assertEqual(bindings, [[subject]] * 3)

    def test_set_flag_rejects_numeric_names(self):
        for create in ("true", "false"):
            with self.subTest(create=create):
                result = self.render("--set", f"serviceAccount.create={create}",
                                     "--set", "serviceAccount.name=123")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("serviceAccount.name must be a string", result.stderr)

    def test_set_flag_rejects_false_in_place_of_account_settings(self):
        result = self.render("--set", "serviceAccount=false")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("serviceAccount must be a map. Set serviceAccount.create=false", result.stderr)

    def test_string_flag_rejects_false_for_account_creation(self):
        result = self.render("--set-string", "serviceAccount.create=false",
                             "--set", "serviceAccount.name=external-sa")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("serviceAccount.create must be a boolean", result.stderr)
        self.assertIn("--set serviceAccount.create=false", result.stderr)


if __name__ == "__main__":
    unittest.main()
