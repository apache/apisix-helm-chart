#!/usr/bin/env python3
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
"""Render regression checks; run with Python 3, PyYAML and Helm 3."""
import pathlib
import copy
import subprocess
import tempfile
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts/apisix"
class StrictLoader(yaml.SafeLoader):
    pass

def mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ValueError(f"Duplicate YAML key: {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result
StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)

def render(values=None, release="my-apisix", fail=False):
    values = copy.deepcopy(values or {})
    values.setdefault("etcd", {}).setdefault("auth", {}).setdefault("token", {})["enabled"] = False
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml") as f:
        yaml.safe_dump(values or {}, f); f.flush()
        proc = subprocess.run(["helm", "template", release, str(CHART), "-n", "gateway", "-f", f.name], capture_output=True, text=True)
    if fail:
        assert proc.returncode, "Expected invalid values to fail"
        return proc.stderr
    assert proc.returncode == 0, proc.stderr
    docs = [d for d in yaml.load_all(proc.stdout, Loader=StrictLoader) if d]
    ids = [(d["apiVersion"], d["kind"], d["metadata"].get("namespace", "gateway"), d["metadata"]["name"]) for d in docs]
    assert len(ids) == len(set(ids)), "Duplicate resource identities"
    for d in docs:
        if d["kind"] == "ConfigMap" and "config.yaml" in d.get("data", {}):
            yaml.load(d["data"]["config.yaml"], Loader=StrictLoader)
    return docs

def objects(docs, kind):
    return [d for d in docs if d["kind"] == kind]

def config(docs):
    return yaml.safe_load(next(d["data"]["config.yaml"] for d in docs if d["kind"] == "ConfigMap" and "config.yaml" in d.get("data", {}) and "apisix" in yaml.safe_load(d["data"]["config.yaml"])))

docs = render({"apisix": {"admin": {"allow": {"ipList": []}}}})
assert config(docs)["deployment"]["admin"]["allow_admin"] == ["127.0.0.1/32", "::1/128"]
docs = render({"ingress-controller": {"enabled": True}})
allow = config(docs)["deployment"]["admin"]["allow_admin"]
assert "0.0.0.0/0" not in allow and "::/0" not in allow
assert "10.0.0.0/8" in allow and "fc00::/7" in allow
docs = render({"apisix": {"admin": {"allow": {"ipList": ["0.0.0.0/0", "::/0"]}}}})
assert config(docs)["deployment"]["admin"]["allow_admin"] == ["0.0.0.0/0", "::/0"]

# A release created with the previous chart defaults keeps those effective
# values when Helm reuses its stored values. This is the compatibility path.
old_release_values = {
    "apisix": {"admin": {"allow": {
        "ipList": ["127.0.0.1/24"],
        "ingressControllerExtraIpList": ["0.0.0.0/0", "::/0"],
    }}},
    "ingress-controller": {"enabled": True},
}
old_upgrade = config(render(old_release_values, release="upgrade-reuse"))["deployment"]["admin"]["allow_admin"]
assert old_upgrade == ["127.0.0.1/24", "0.0.0.0/0", "::/0"], old_upgrade

# A release that did not persist those fields adopts the safer chart defaults.
new_upgrade = config(render({"ingress-controller": {"enabled": True}}, release="upgrade-defaults"))["deployment"]["admin"]["allow_admin"]
assert new_upgrade == ["127.0.0.1/24", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"], new_upgrade

print("admin_allowlist: passed")
