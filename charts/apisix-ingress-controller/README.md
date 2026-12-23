# Apache APISIX ingress controller

[APISIX Ingress controller](https://github.com/apache/apisix-ingress-controller/) for Kubernetes using Apache APISIX as a high performance reverse proxy and load balancer.

If you have installed multiple ingress controller, add the `kubernetes.io/ingress.class: apisix` annotation to your Ingress resources.

This chart bootstraps an apisix-ingress-controller deployment on a [Kubernetes](http://kubernetes.io) cluster using the [Helm](https://helm.sh) package manager.

## Cluster-owned CRD lifecycle

APISIX CRDs stay in the chart's static `crds/` directory. Helm installs missing
CRDs before rendering resources such as GatewayProxy. Existing CRDs are skipped;
Helm neither upgrades nor deletes these CRDs when upgrading or uninstalling the
application release. Do not move them into workload templates or add application
release ownership annotations to shared definitions.

Choose one cluster platform owner to manage APISIX CRD upgrades. Application
releases managed by that owner should install with `--skip-crds`. Before an
upgrade, back up CRs, inspect `status.storedVersions`, review schema and served
version changes, and apply the CRDs from the exact target chart artifact:

```sh
helm pull apisix/apisix-ingress-controller --version <target-version> --untar
kubectl diff -f apisix-ingress-controller/crds/
kubectl apply --server-side --field-manager=apisix-crd-owner -f apisix-ingress-controller/crds/
kubectl wait --for=condition=Established --timeout=60s -f apisix-ingress-controller/crds/
# Then upgrade controller/application releases using the same target version.
```

Run these commands against the intended cluster with platform authorization.
Do not use `--force-conflicts` without reviewing field ownership. Validate
existing custom resources against the new schema and follow a storage-version
migration before removing a stored version. Roll back workloads separately;
automatically reverting CRD schemas can make persisted resources unreadable.
Uninstalling an application is not permission to delete cluster CRDs or CRs.

Gateway API definitions have a separate owner and release lifecycle. For a
platform-managed Gateway API installation, disable
`crds.gatewayAPI.enabled` before installing this controller. Review the
`gateway-api-crds.yaml` template when choosing that setting; `--skip-crds` only
controls static `crds/`, not CRDs rendered by templates.

## Prerequisites

Check the controller image and the exact CRD bundle against the target API
server before installation. The default Gateway API bundle includes
`ValidatingAdmissionPolicy` and `ValidatingAdmissionPolicyBinding` at
`admissionregistration.k8s.io/v1`; Kubernetes 1.16 alone does not satisfy this
default installation requirement. Confirm these APIs with `kubectl api-resources
--api-group=admissionregistration.k8s.io` and review the selected Gateway API
bundle's Kubernetes compatibility requirements.

These admission policies are cluster-scoped resources with the same owner and
upgrade lifecycle as the Gateway API bundle. `--skip-crds` does not skip them.
When the platform owns that bundle, set `crds.gatewayAPI.enabled=false` to skip
both its CRDs and admission policies, and supply a compatible installation.

## Get Repo Info

```console
helm repo add apisix https://apache.github.io/apisix-helm-chart
helm repo update
```

## Install Chart

**Important:** only helm3 is supported

```console
helm install [RELEASE_NAME] apisix/apisix-ingress-controller --namespace ingress-apisix --create-namespace
```

The command deploys apisix-ingress-controller on the Kubernetes cluster in the default configuration.

_See [configuration](#configuration) below._

_See [helm install](https://helm.sh/docs/helm/helm_install/) for command documentation._

## Uninstall Chart

```console
helm uninstall [RELEASE_NAME] --namespace ingress-apisix
```

This deletes the release and its application resources. APISIX CRDs from the
static `crds/` directory remain installed. Gateway API CRDs and admission policies
rendered by this chart also remain because they carry
`helm.sh/resource-policy: keep`. Their lifecycle belongs to the cluster platform
owner described above; review retained resources and their ownership before
reinstalling the chart or transferring management to another release.

_See [helm uninstall](https://helm.sh/docs/helm/helm_uninstall/) for command documentation._

## Upgrading Chart

```console
helm upgrade [RELEASE_NAME] [CHART] --install
```

_See [helm upgrade](https://helm.sh/docs/helm/helm_upgrade/) for command documentation._

### adc 0.33.1 in 1.5.2

Chart 1.5.2 upgrades the adc sidecar from 0.27.1 to 0.33.1. With the `apisix` provider, the
first sync after the upgrade adds the `managed-by: adc` label to every resource that adc
manages, so each of them is written to the data plane once. Later syncs only write real changes.

The adc sidecar probes are now configurable through `deployment.adcContainer.livenessProbe`
and `deployment.adcContainer.readinessProbe`. The readiness probe timeout defaults to 10s
instead of the Kubernetes default of 1s.

### ServiceMonitor namespace in 1.5.1

Starting with chart 1.5.1, an enabled ServiceMonitor defaults to the Helm release namespace
instead of `monitoring`. The `serviceMonitor.namespace` option still supports an explicit namespace.

If your Prometheus instance only discovers ServiceMonitors in `monitoring`, keep the previous
placement by adding the following to your upgrade values:

```yaml
serviceMonitor:
  namespace: monitoring
```

Alternatively, update the Prometheus ServiceMonitor namespace selector to include the Helm
release namespace so that it can discover the ServiceMonitor in its new location.

## Configuration

See [Customizing the Chart Before Installing](https://helm.sh/docs/intro/using_helm/#customizing-the-chart-before-installing). To see all configurable options with detailed comments, visit the chart's [values.yaml](./values.yaml), or run these configuration commands:

```console
helm show values apisix/apisix-ingress-controller
```

### Host networking

Host networking defaults to `false`, including when upgrading a release that predates
`deployment.hostNetwork` with `--reuse-values`. Set `deployment.hostNetwork` to the boolean
`true` to use the node network and the `ClusterFirstWithHostNet` DNS policy. The manager
ports (8080, 8081 and 9443) and the adc-server port (3001) then bind directly to the node.

For high availability, run at least two controller replicas on separate nodes. With two
replicas, Kubernetes' default rolling update starts a third Pod before scaling down an
old one. Leave an eligible node with the controller ports free so the new Pod can start.
On a single node, a rollout can stall while the old Pod holds those ports.

### Pod priority

`priorityClassName` field referenced a name of a created `PriorityClass` object. Check [here](https://kubernetes.io/docs/concepts/scheduling-eviction/pod-priority-preemption) for more details.

### Security context

A security context provides us with a way to define privilege and access control for a Pod or even at the container level.

Check [here](https://kubernetes.io/docs/reference/generated/kubernetes-api/v1.23/#securitycontext-v1-core) to see the SecurityContext resource with more detail.

Check also [here](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/) to see a full explanation and some examples to configure the security context.

Right below you have an example of the security context configuration. In this case, we define that all the processes in the container will run with user ID 1000.

```yaml
...

spec:
  securityContext:
    runAsUser: 1000
    runAsGroup: 3000
...
```

The same for the group definition, where we define the primary group of 3000 for all processes.

**It's quite important to know, if the `runAsGroup` is omited, the primary group will be root(0)**, which in some cases goes against some security policies.

To define this configuration at the **pod level**, you need to set:

```yaml
    --set podSecurityContext.runAsUser=«VALUE»
    --set podSecurityContext.runAsGroup=«VALUE»
    ...
```

The same for container level, you need to set:

```yaml
    --set securityContext.runAsUser=«VALUE»
    --set SecurityContext.runAsGroup=«VALUE»
    ...
```

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| apisix.adminService.name | string | `"apisix-admin"` |  |
| apisix.adminService.namespace | string | `"apisix-ingress"` |  |
| apisix.adminService.port | int | `9180` |  |
| autoscaling.enabled | bool | `false` |  |
| autoscaling.minReplicas | int | `1` |  |
| config.controllerName | string | `"apisix.apache.org/apisix-ingress-controller"` |  |
| config.disableGatewayAPI | bool | `false` |  |
| config.enableHTTP2 | bool | `false` |  |
| config.execADCTimeout | string | `"15s"` |  |
| config.kubernetes.defaultIngressClass | bool | `false` |  |
| config.kubernetes.ingressClass | string | `"apisix"` |  |
| config.leaderElection.disable | bool | `false` |  |
| config.leaderElection.id | string | `"apisix-ingress-controller-leader"` |  |
| config.leaderElection.leaseDuration | string | `"15s"` |  |
| config.leaderElection.renewDeadline | string | `"10s"` |  |
| config.leaderElection.retryPeriod | string | `"2s"` |  |
| config.listenerPortMatchMode | string | `"auto"` |  |
| config.logLevel | string | `"info"` |  |
| config.metricsAddr | string | `":8080"` |  |
| config.namespaceSelector | list | `[]` | Label selectors of the namespaces whose Ingress and apisix.apache.org/v2 resources the controller handles. A namespace is selected when its labels match all entries; an empty list selects all namespaces. Gateway API resources are not filtered. e.g. `["team=a", "env=prod"]` |
| config.probeAddr | string | `":8081"` |  |
| config.provider.initSyncDelay | string | `"20m"` |  |
| config.provider.syncPeriod | string | `"1m"` |  |
| config.provider.type | string | `"apisix"` |  |
| config.secureMetrics | bool | `false` |  |
| crds.gatewayAPI.enabled | bool | `true` | Enable or disable installing the Gateway API standard channel CRDs |
| deployment.adcContainer | object | `{"config":{"logLevel":"info"},"image":{"repository":"ghcr.io/api7/adc","tag":"0.33.1"},"livenessProbe":{"initialDelaySeconds":10,"periodSeconds":10,"timeoutSeconds":10},"readinessProbe":{"initialDelaySeconds":5,"periodSeconds":5,"timeoutSeconds":10}}` | Set adc sidecar container configuration |
| deployment.affinity | object | `{}` |  |
| deployment.annotations | object | `{}` | Add annotations to Apache APISIX ingress controller resource |
| deployment.image.pullPolicy | string | `"IfNotPresent"` |  |
| deployment.image.repository | string | `"apache/apisix-ingress-controller"` |  |
| deployment.image.tag | string | `"2.3.0"` |  |
| deployment.imagePullSecrets | list | `[]` |  |
| deployment.nodeSelector | object | `{}` |  |
| deployment.podAnnotations | object | `{}` |  |
| deployment.podLabels | object | `{}` | Additional labels with string values for ingress controller Pods. Keys already used by the selector are ignored. |
| deployment.podSecurityContext | object | `{"fsGroup":2000}` | Set security context for the pod fsGroup: 2000 ensures containers can share Unix socket files via a common group. |
| deployment.priorityClassName | string | `""` | Set the [priorityClassName](https://kubernetes.io/docs/concepts/scheduling-eviction/pod-priority-preemption/#pod-priority) for the ingress controller pods |
| deployment.replicas | int | `1` |  |
| deployment.resources | object | `{}` | Set pod resource requests & limits |
| deployment.tolerations | list | `[]` |  |
| deployment.topologySpreadConstraints | list | `[]` | Topology Spread Constraints for pod assignment spread across your cluster among failure-domains ref: https://kubernetes.io/docs/concepts/workloads/pods/pod-topology-spread-constraints/#spread-constraints-for-pods |
| fullnameOverride | string | `""` |  |
| gatewayProxy.createDefault | bool | `false` | Controls whether to create a default GatewayProxy custom resource. |
| gatewayProxy.name | string | `""` | Name of the GatewayProxy that the IngressClass references, in the release namespace. Rendered once per chart with `tpl`. An unset name or one that renders to empty defaults to `<release name>-config` only with `createDefault: true`. With `createDefault: false`, an empty name omits the IngressClass parameters. Set a non-empty name with `createDefault: false` to reference a GatewayProxy created outside this chart, for example by the apisix chart. |
| gatewayProxy.pluginMetadata | object | `{}` | Global plugin metadata shared by all instances of the same plugin. |
| gatewayProxy.plugins | list | `[]` | List of global plugins to be enabled on the GatewayProxy. |
| gatewayProxy.provider | object | `{"controlPlane":{"auth":{"adminKey":{"value":"edd1c9f034335f136f87ad84b625c8f1","valueFrom":{}},"type":"AdminKey"},"endpoints":[],"service":{"name":"","port":9180}},"type":"ControlPlane"}` | Configuration for the GatewayProxy provider connection |
| gatewayProxy.provider.controlPlane | object | `{"auth":{"adminKey":{"value":"edd1c9f034335f136f87ad84b625c8f1","valueFrom":{}},"type":"AdminKey"},"endpoints":[],"service":{"name":"","port":9180}}` | ControlPlane provider specific configuration Either `endpoints` or `service` must be specified, but not both. |
| gatewayProxy.provider.controlPlane.auth | object | `{"adminKey":{"value":"edd1c9f034335f136f87ad84b625c8f1","valueFrom":{}},"type":"AdminKey"}` | Authentication configuration for control plane connection |
| gatewayProxy.provider.controlPlane.auth.adminKey | object | `{"value":"edd1c9f034335f136f87ad84b625c8f1","valueFrom":{}}` | AdminKey authentication configuration. Either `value` or `valueFrom` must be specified, but not both. |
| gatewayProxy.provider.controlPlane.auth.adminKey.value | string | `"edd1c9f034335f136f87ad84b625c8f1"` | The admin key value for authentication. |
| gatewayProxy.provider.controlPlane.auth.adminKey.valueFrom | object | `{}` | Reference to admin key stored in a Kubernetes Secret |
| gatewayProxy.provider.controlPlane.auth.type | string | `AdminKey` | Authentication type. Only `AdminKey` is currently supported. |
| gatewayProxy.provider.controlPlane.endpoints | list | `[]` | List of APISIX control plane Admin API endpoints. example: ["http://apisix-admin.default.svc.cluster.local:9180"] |
| gatewayProxy.provider.controlPlane.service | object | `{"name":"","port":9180}` | Alternatively, reference a Kubernetes Service for the APISIX Admin API. |
| gatewayProxy.provider.type | string | `"ControlPlane"` | Specifies the provider type for the GatewayProxy. |
| gatewayProxy.publishService | string | `""` | LoadBalancer-type Service whose external address the controller uses to update the status of Ingress resources. |
| gatewayProxy.statusAddress | list | `[]` | External IP addresses that the controller uses to populate the status field of GatewayProxy or Ingress resources for developers to access. |
| labelsOverride | object | `{}` | Override default labels assigned to Apache APISIX ingress controller resource |
| nameOverride | string | `""` | Default values for apisix-ingress-controller. This is a YAML-formatted file. Declare variables to be passed into your templates.  |
| podDisruptionBudget | object | `{"enabled":false,"maxUnavailable":1,"minAvailable":"90%"}` | See https://kubernetes.io/docs/tasks/run-application/configure-pdb/ for more details |
| podDisruptionBudget.enabled | bool | `false` | Enable or disable podDisruptionBudget |
| podDisruptionBudget.maxUnavailable | int | `1` | Set the maxUnavailable of podDisruptionBudget |
| podDisruptionBudget.minAvailable | string | `"90%"` | Set the `minAvailable` of podDisruptionBudget. You can specify only one of `maxUnavailable` and `minAvailable` in a single PodDisruptionBudget. See [Specifying a Disruption Budget for your Application](https://kubernetes.io/docs/tasks/run-application/configure-pdb/#specifying-a-poddisruptionbudget) for more details |
| serviceMonitor.annotations | object | `{}` | @param serviceMonitor.annotations ServiceMonitor annotations |
| serviceMonitor.enabled | bool | `false` | Enable or disable ServiceMonitor |
| serviceMonitor.interval | string | `"15s"` | @param serviceMonitor.interval Interval at which metrics should be scraped |
| serviceMonitor.labels | object | `{}` | @param serviceMonitor.labels ServiceMonitor extra labels |
| serviceMonitor.metricRelabelings | object | `{}` | @param serviceMonitor.metricRelabelings MetricRelabelConfigs to apply to samples before ingestion. ref: https://prometheus.io/docs/prometheus/latest/configuration/configuration/#metric_relabel_configs |
| serviceMonitor.namespace | string | `""` | @param serviceMonitor.namespace Namespace in which to create the ServiceMonitor. Leave empty to use the release namespace. |
| webhook.annotations | object | `{}` | Annotations for the ValidatingWebhookConfiguration, e.g. `cert-manager.io/inject-ca-from: <namespace>/<certificate>` so cert-manager's cainjector maintains the webhook caBundle. Only use CA injection with `certificate.provided: true` and `certificate.caBundle` unset; otherwise the injected CA replaces the chart-generated one and the webhook TLS handshake fails. |
| webhook.certificate.provided | bool | `false` | Set to true if you want to provide your own certificate |
| webhook.enabled | bool | `true` | Enable or disable admission webhook |
| webhook.failurePolicy | string | `"Ignore"` | Failure policy for the webhook (Fail or Ignore) |
| webhook.port | int | `9443` | The port for the webhook server to listen on |
| webhook.timeoutSeconds | int | `10` | Timeout in seconds for the webhook |
