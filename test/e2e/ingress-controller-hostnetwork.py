#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Upgrade a controller release and roll out a host-networked Pod on a single kind node."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import unittest

import yaml


CHART = Path(__file__).resolve().parents[2] / "charts/apisix-ingress-controller"


class HostNetworkUpgradeTest(unittest.TestCase):
    def test_upgrade_and_single_node_rollout(self):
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

        def stored_deployment():
            manifest = subprocess.check_output([helm, "get", "manifest", release, *namespace])
            deployments = [doc for doc in yaml.safe_load_all(manifest) if doc and doc["kind"] == "Deployment"]
            self.assertEqual(len(deployments), 1)
            return deployments[0]

        pod = stored_deployment()["spec"]["template"]["spec"]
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
        deployment = stored_deployment()
        pod = deployment["spec"]["template"]["spec"]
        self.assertIs(pod["hostNetwork"], True)
        self.assertEqual(pod["dnsPolicy"], "ClusterFirstWithHostNet")
        self.check_host_port_rollout(release, deployment)

    def check_host_port_rollout(self, namespace, deployment):
        # Keep the chart's host network, port declarations and Deployment strategy.
        # Pause containers let the real scheduler exercise the rollout without pulling the application images.
        nodes = json.loads(subprocess.check_output(["kubectl", "get", "nodes", "-o", "json"]))["items"]
        self.assertEqual(len(nodes), 1, "the port-reuse regression requires a single-node kind cluster")
        pause_images = [name for image in nodes[0]["status"]["images"] for name in image["names"]
                        if name.startswith("registry.k8s.io/pause:")]
        self.assertTrue(pause_images, "the kind node must have its pause image cached")
        containers = [
            {"name": c["name"], "image": pause_images[0], "imagePullPolicy": "Never",
             "args": None, "readinessProbe": None, "livenessProbe": None}
            for c in deployment["spec"]["template"]["spec"]["containers"]
        ]
        patch = {"spec": {"replicas": 1, "template": {"spec": {"containers": containers}}}}
        kubectl = ["kubectl", "--namespace", namespace]
        target = "deployment/" + deployment["metadata"]["name"]
        subprocess.run([*kubectl, "patch", target, "--type=strategic", "-p", json.dumps(patch)], check=True)

        def ready_pod():
            try:
                subprocess.run([*kubectl, "rollout", "status", target, "--timeout=90s"], check=True)
            except subprocess.CalledProcessError:
                subprocess.run([*kubectl, "get", "events", "--field-selector", "reason=FailedScheduling"])
                raise
            pods = json.loads(subprocess.check_output([*kubectl, "get", "pods", "-o", "json"]))["items"]
            active = [p for p in pods if not p["metadata"].get("deletionTimestamp")]
            self.assertEqual(len(active), 1)
            pod = active[0]
            self.assertIs(pod["spec"]["hostNetwork"], True)
            self.assertCountEqual([p["hostPort"] for c in pod["spec"]["containers"] for p in c["ports"]],
                                  [8080, 3001])
            self.assertIn(("Ready", "True"), [(c["type"], c["status"]) for c in pod["status"]["conditions"]])
            return pod["metadata"]["uid"]

        previous_uid = ready_pod()
        subprocess.run([*kubectl, "rollout", "restart", target], check=True)
        self.assertNotEqual(previous_uid, ready_pod(), "the rollout must replace the ready host-networked pod")


if __name__ == "__main__":
    unittest.main(verbosity=2)
