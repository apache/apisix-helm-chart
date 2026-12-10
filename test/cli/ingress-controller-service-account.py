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
    def render(self, create, flag, name):
        return subprocess.run(
            [HELM, "template", "service-account-test", str(CHART),
             "--namespace", "ingress-test", "--set", f"serviceAccount.create={create}",
             flag, f"serviceAccount.name={name}"],
            capture_output=True, text=True,
        )

    def test_string_flag_preserves_account_names(self):
        # PyYAML also resolves unquoted "yes" and "on" to booleans, as Kubernetes does.
        for create in ("true", "false"):
            for name in ("123", "true", "false", "null", "yes", "on", "2.5"):
                with self.subTest(create=create, name=name):
                    result = self.render(create, "--set-string", name)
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
                result = self.render(create, "--set", "123")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("serviceAccount.name must be a string", result.stderr)


if __name__ == "__main__":
    unittest.main()
