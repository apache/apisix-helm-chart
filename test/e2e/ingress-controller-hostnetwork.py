#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Upgrade a controller release whose chart predates deployment.hostNetwork."""

import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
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
        self.check_failed_upgrade_rolls_back(helm, release, namespace, deployment)

    def check_failed_upgrade_rolls_back(self, helm, release, namespace, deployment):
        nodes = json.loads(subprocess.check_output(["kubectl", "get", "nodes", "-o", "json"]))["items"]
        self.assertEqual(len(nodes), 1, "this regression requires a single-node kind cluster")
        pause_image = next(name for image in nodes[0]["status"]["images"] for name in image["names"]
                           if name.startswith("registry.k8s.io/pause:"))

        # Record a healthy pause Pod template in Helm's release history for the rollback.
        # Keep the chart's Deployment strategy, host network and port declarations.
        deployment["spec"]["replicas"] = 1
        for container in deployment["spec"]["template"]["spec"]["containers"]:
            container["image"] = pause_image
            container["imagePullPolicy"] = "Never"
            for key in ("args", "readinessProbe", "livenessProbe"):
                container.pop(key, None)
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "controller"
            shutil.copytree(CHART, fixture)
            (fixture / "templates/deployment.yaml").write_text(yaml.safe_dump(deployment), encoding="utf-8")
            subprocess.run([helm, "upgrade", release, str(fixture), *namespace, "--reuse-values",
                            "--set", "deployment.replicas=1"], check=True)

        kubectl = ["kubectl", *namespace]
        target = "deployment/" + deployment["metadata"]["name"]

        def ready_pod():
            subprocess.run([*kubectl, "rollout", "status", target, "--timeout=90s"], check=True)
            pods = json.loads(subprocess.check_output([*kubectl, "get", "pods", "-o", "json"]))["items"]
            active = [p for p in pods if not p["metadata"].get("deletionTimestamp")]
            self.assertEqual(len(active), 1)
            pod = active[0]
            self.assertIs(pod["spec"]["hostNetwork"], True)
            self.assertEqual({c["image"] for c in pod["spec"]["containers"]}, {pause_image})
            self.assertCountEqual([p["hostPort"] for c in pod["spec"]["containers"] for p in c["ports"]],
                                  [8080, 3001])
            self.assertIn(("Ready", "True"), [(c["type"], c["status"]) for c in pod["status"]["conditions"]])
            return pod["metadata"]["uid"]

        original_uid = ready_pod()
        history = [helm, "history", release, *namespace, "-o", "json"]
        previous = json.loads(subprocess.check_output(history))[-1]["revision"]
        version = subprocess.check_output([helm, "version", "--short"], text=True)
        rollback = "--rollback-on-failure" if version.startswith("v4.") else "--atomic"
        failed = subprocess.run([
            helm, "upgrade", release, str(CHART), *namespace, "--reuse-values", "--wait", rollback, "--timeout", "30s",
            "--set", "deployment.image.repository=registry.invalid/hostnetwork-unavailable",
            "--set", "deployment.image.pullPolicy=Never",
        ], capture_output=True, text=True)
        revisions = json.loads(subprocess.check_output(history))
        self.assertNotEqual(failed.returncode, 0, f"unready upgrade succeeded: {revisions[-1]}")
        self.assertEqual([(r["revision"], r["status"]) for r in revisions[-2:]],
                         [(previous + 1, "failed"), (previous + 2, "deployed")], failed.stderr)
        self.assertRegex(revisions[-2]["description"], "deadline exceeded|timed out", failed.stderr)
        self.assertEqual(revisions[-1]["description"], f"Rollback to {previous}")
        self.assertEqual(ready_pod(), original_uid, "the previous revision must stay ready during the failed surge")
        print(f"Upgrade exited {failed.returncode}, revision {previous + 2} rolled back to {previous}", flush=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
