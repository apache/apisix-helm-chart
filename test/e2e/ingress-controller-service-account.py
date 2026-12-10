#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Upgrade a real release from OLD_INGRESS_CHART, which predates configurable accounts."""

import json
import os
from pathlib import Path
import subprocess
import unittest
from uuid import uuid4


CHART = Path(__file__).resolve().parents[2] / "charts/apisix-ingress-controller"
HELM = os.environ.get("HELM", "helm")


class ServiceAccountUpgradeTest(unittest.TestCase):
    def helm(self, *args):
        return subprocess.check_output(
            [HELM, *args, "--namespace", self.namespace], text=True,
        )

    def assert_accounts(self, name, created, expected_annotations=None):
        resources = subprocess.check_output(
            ["kubectl", "get", "serviceaccounts,deployments,rolebindings,clusterrolebindings",
             "--namespace", self.namespace, "-o", "json"], text=True,
        )
        owned = []
        for obj in json.loads(resources)["items"]:
            metadata_annotations = obj["metadata"].get("annotations", {})
            if (metadata_annotations.get("meta.helm.sh/release-name") == self.release
                    and metadata_annotations.get("meta.helm.sh/release-namespace") == self.namespace):
                owned.append(obj)

        accounts = [obj["metadata"] for obj in owned if obj["kind"] == "ServiceAccount"]
        self.assertEqual([account["name"] for account in accounts], [name] if created else [])
        for key, value in (expected_annotations or {}).items():
            self.assertEqual(accounts[0]["annotations"].get(key), value)
        deployments = [(obj["metadata"]["name"], obj["spec"]["template"]["spec"]["serviceAccountName"])
                       for obj in owned if obj["kind"] == "Deployment"]
        self.assertEqual(deployments, [(self.release + "-controller", name)])
        bindings = [obj for obj in owned if obj["kind"] in ("RoleBinding", "ClusterRoleBinding")]
        prefix = self.release + "-apisix-ingress-"
        self.assertCountEqual(
            [(obj["kind"], obj["metadata"]["name"]) for obj in bindings],
            [("ClusterRoleBinding", prefix + "manager-rolebinding"),
             ("ClusterRoleBinding", prefix + "metrics-auth-rolebinding"),
             ("RoleBinding", prefix + "leader-election-rolebinding")],
        )
        for obj in bindings:
            self.assertEqual(obj["subjects"], [
                {"kind": "ServiceAccount", "name": name, "namespace": self.namespace},
            ], obj["metadata"]["name"])

    def test_upgrade_with_reused_values(self):
        old_chart = os.environ["OLD_INGRESS_CHART"]
        self.release = "sa-upgrade-" + uuid4().hex[:8]
        self.namespace = self.release + "-ns"
        subprocess.run(["kubectl", "create", "namespace", self.namespace], check=True)
        self.addCleanup(subprocess.run, ["kubectl", "delete", "namespace", self.namespace, "--wait=false"],
                        check=True)
        self.addCleanup(subprocess.run, [HELM, "uninstall", self.release, "--namespace", self.namespace,
                                         "--ignore-not-found"], check=True)
        self.helm("install", self.release, old_chart, "--skip-crds", "--set", "crds.gatewayAPI.enabled=false",
                  "--set", "webhook.enabled=false", "--set", "deployment.replicas=0",
                  "--set", "config.kubernetes.ingressClass=" + self.release,
                  "--set", "fullnameOverride=" + self.release + "-controller")
        old_values = json.loads(self.helm("get", "values", self.release, "--all", "-o", "json"))
        self.assertNotIn("serviceAccount", old_values)
        self.assert_accounts(self.release, created=True)

        # Without a historical create default Helm can pass an explicit null through.
        result = subprocess.run(
            [HELM, "upgrade", self.release, CHART, "--namespace", self.namespace,
             "--reuse-values", "--set-json", "serviceAccount.create=null", "--dry-run=server"],
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("serviceAccount.create must be a boolean", result.stderr)

        self.helm("upgrade", self.release, CHART, "--reuse-values")
        self.assert_accounts(self.release, created=True)

        # Start each partial override from the original release's defaults.
        self.helm("rollback", self.release, "1")
        self.helm("upgrade", self.release, CHART, "--reuse-values",
                  "--set-string", "serviceAccount.annotations.team=ingress")
        self.assert_accounts(self.release, created=True, expected_annotations={"team": "ingress"})

        self.helm("rollback", self.release, "1")
        self.helm("upgrade", self.release, CHART, "--reuse-values", "--set", "serviceAccount.name=custom-sa")
        self.assert_accounts("custom-sa", created=True)

        self.helm("rollback", self.release, "1")
        self.helm("upgrade", self.release, CHART, "--reuse-values", "--set", "serviceAccount.create=false")
        self.assert_accounts("default", created=False)
        subprocess.run(["kubectl", "create", "serviceaccount", "external-sa",
                        "--namespace", self.namespace], check=True)
        self.helm("upgrade", self.release, CHART, "--reuse-values", "--set", "serviceAccount.name=external-sa")
        self.assert_accounts("external-sa", created=False)


if __name__ == "__main__":
    unittest.main()
