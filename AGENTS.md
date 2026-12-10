# Contributing with coding agents

## Helm template unit tests

- Use `helm-unittest` for every Helm template rendering or validation unit test.
- Keep tests in the owning chart: `charts/<chart>/tests/*_test.yaml`.
- Group suites by behavior or template and give each case a descriptive name.
- Do not add Python or Shell scripts for template rendering or assertions.
- Cover defaults, changed branches, invalid inputs, and relevant boundary values.
- Use native assertions for resource selection, errors, strings, and embedded YAML.
- Keep fixtures under the owning chart's `tests/` directory.
- Tests must run without a Kubernetes cluster.
- Use the plugin version pinned in `.github/workflows/ci.yaml` (currently v1.3.0).
- The plugin embeds a Helm SDK; its renderer version differs from the invoking CLI.

## Local verification

Run the test invocations below from the repository root with Helm and
the pinned plugin installed:

```sh
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo add apisix https://apache.github.io/apisix-helm-chart
helm dependency build charts/apisix
helm unittest charts/apisix --file "tests/**/*_test.yaml"
helm unittest charts/apisix-ingress-controller --file "tests/**/*_test.yaml"
helm unittest charts/apisix --skip-schema-validation --file tests/custom-plugins_skip-schema.yaml
# The legacy suites need old defaults and are excluded from *_test.yaml.
legacy_dir="$(mktemp -d)"
python3 -m venv "$legacy_dir/python"
"$legacy_dir/python/bin/python" -m pip install PyYAML==6.0.4
"$legacy_dir/python/bin/python" test/prepare-old-values-chart.py "$legacy_dir/apisix"
test -s "$legacy_dir/apisix/tests/etcd-access_old-values.yaml"
test -s "$legacy_dir/apisix/tests/upstream-healthcheck_old-values.yaml"
helm unittest "$legacy_dir/apisix" --file "tests/*_old-values.yaml"
helm lint charts/apisix charts/apisix-ingress-controller
git diff --check
```

Also package changed charts into a temporary directory with `helm package`.
Inspect each `.tgz` and ensure no `tests/` directory or test fixture is included.

## Chart changes

- Keep changes scoped to the requested feature or fix.
- After changing `values.yaml` fields or comments, run the repository's pinned
  `helm-docs` version to synchronize the affected chart's `README.md`.
- Do not manually edit generated values tables in the README.
- Normally bump `version` in `Chart.yaml` in the PR that changes the chart,
  following SemVer. Before deciding on the new version, review the current PR
  and all merged PRs affecting that chart since its last release, checking for
  breaking changes, regressions, and release blockers. If there are any blockers
  or the release timing is unclear, ask a maintainer whether to defer the
  version bump.
- When adding a chart or a test directory, ensure the chart's `.helmignore`
  excludes `tests/`.
- Do not remove regression coverage when replacing test implementations.

## Runtime end-to-end tests

- Reserve `test/e2e/` for runtime tests requiring a real Kubernetes cluster,
  such as kind, with actual installation, upgrade, networking, or authentication.
- Keep those tests distinct from cluster-free template unit tests.
- Preserve real Helm and Kubernetes version coverage in runtime CI jobs.
