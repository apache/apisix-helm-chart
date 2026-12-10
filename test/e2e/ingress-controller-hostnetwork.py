#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Upgrade a controller release whose chart predates deployment.hostNetwork."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import unittest

import yaml


CHART = Path(__file__).resolve().parents[2] / "charts/apisix-ingress-controller"


class HostNetworkUpgradeTest(unittest.TestCase):
    def test_reuse_values_and_cli_types(self):
        helm = os.environ.get("HELM", "helm")
        old_chart = os.environ["OLD_INGRESS_CHART"]
        release = "hostnet-" + secrets.token_hex(4)
        namespace = ["--namespace", release]
        subprocess.run(["kubectl", "create", "namespace", release], check=True)
        self.addCleanup(subprocess.run, ["kubectl", "delete", "namespace", release, "--wait=false"], check=True)
        self.addCleanup(subprocess.run, [helm, "uninstall", release, *namespace, "--ignore-not-found"],
                        check=True)
        subprocess.run([
            helm, "install", release, old_chart, *namespace, "--skip-crds",
            "--set", "crds.gatewayAPI.enabled=false", "--set", "webhook.enabled=false",
            "--set", "deployment.replicas=0", "--set", f"config.kubernetes.ingressClass={release}",
        ], check=True)
        old_values = json.loads(subprocess.check_output(
            [helm, "get", "values", release, *namespace, "--all", "-o", "json"]
        ))
        self.assertNotIn("hostNetwork", old_values["deployment"])

        upgrade = [helm, "upgrade", release, str(CHART), *namespace, "--reuse-values", "--skip-crds"]
        subprocess.run(upgrade, check=True)

        def stored_pod_spec():
            manifest = subprocess.check_output([helm, "get", "manifest", release, *namespace])
            pods = [doc["spec"]["template"]["spec"] for doc in yaml.safe_load_all(manifest)
                    if doc and doc["kind"] == "Deployment"]
            self.assertEqual(len(pods), 1)
            return pods[0]

        pod = stored_pod_spec()
        self.assertNotIn("hostNetwork", pod)
        self.assertNotIn("dnsPolicy", pod)

        install = [helm, "install", release + "-null", str(CHART), *namespace, "--dry-run=client", "--skip-crds"]
        ordinary_upgrade = [helm, "upgrade", release, str(CHART), *namespace, "--dry-run=client"]
        for command, flag, value in (
            (install, "--set-json", "null"),
            (ordinary_upgrade, "--set-json", "null"),
            (upgrade, "--set-json", "null"),
            (upgrade, "--set-string", "true"),
            (upgrade, "--set", "123"),
        ):
            with self.subTest(command=command[1], reuse="--reuse-values" in command, flag=flag, value=value):
                result = subprocess.run(
                    [*command, flag, f"deployment.hostNetwork={value}"], capture_output=True, text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("deployment.hostNetwork must be a boolean", result.stderr)

        subprocess.run([*upgrade, "--set", "deployment.hostNetwork=true"], check=True)
        pod = stored_pod_spec()
        self.assertIs(pod["hostNetwork"], True)
        self.assertEqual(pod["dnsPolicy"], "ClusterFirstWithHostNet")


if __name__ == "__main__":
    unittest.main(verbosity=2)
