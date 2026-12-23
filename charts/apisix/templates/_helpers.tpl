{{/* vim: set filetype=mustache: */}}
{{/*
Expand the name of the chart.
*/}}
{{- define "apisix.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
We truncate at 63 chars because some Kubernetes name fields are limited to this (by the DNS naming spec).
If release name contains chart name it will be used as a full name.
*/}}
{{- define "apisix.untruncatedFullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}{{ .Release.Name }}
{{- else -}}{{ printf "%s-%s" .Release.Name $name }}{{- end -}}
{{- end -}}
{{- end -}}

{{- define "apisix.baseFullname" -}}
{{- include "apisix.untruncatedFullname" . | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "apisix.fullname" -}}
{{- $base := include "apisix.baseFullname" . -}}
{{- if .componentName -}}
{{- $limit := sub 43 (len .componentName) | int -}}
{{- $untruncated := include "apisix.untruncatedFullname" . -}}
{{- if gt (len $untruncated) $limit -}}
{{- $hash := sha256sum $untruncated | trunc 8 -}}
{{- $prefixLimit := sub $limit 10 | int -}}
{{- printf "%s-%s-%s" ($base | trunc $prefixLimit | trimSuffix "-") $hash .componentName -}}
{{- else -}}
{{- printf "%s-%s" ($base | trunc $limit | trimSuffix "-") .componentName -}}
{{- end -}}
{{- else -}}{{ $base }}{{- end -}}
{{- end -}}

{{- define "apisix.suffixedName" -}}
{{- $suffix := .suffix -}}
{{- $context := .context -}}
{{- $name := include "apisix.fullname" $context -}}
{{- if $context.componentName -}}
{{- $limit := sub 62 (len $suffix) | int -}}
{{- printf "%s-%s" ($name | trunc $limit | trimSuffix "-") $suffix | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" $name $suffix | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{/* Resolve each name once per release render in the owning Service's context. */}}
{{- define "apisix.service.name" -}}
{{- $root := .context.rootContext | default .context -}}
{{- $cacheKey := printf "_apisixServiceName_%s" .suffix -}}
{{- if not (hasKey $root $cacheKey) -}}
{{- $template := dict "Name" (printf "%s/%s.yaml" $root.Template.BasePath .template) "BasePath" $root.Template.BasePath -}}
{{- $ctx := merge (dict "Template" $template) $root -}}
{{- if include "apisix.deployment.composed" $root -}}
{{- $_ := set $ctx "componentName" .component -}}
{{- $_ := set $ctx "componentRole" (replace "-" "_" .component) -}}
{{- end -}}
{{- $name := "" -}}
{{- if .override -}}
{{- if not (kindIs "string" .override) -}}
{{- fail (printf "The %s Service name override must be a string" .suffix) -}}
{{- end -}}
{{- $name = tpl .override $ctx | trunc 63 | trimSuffix "-" -}}
{{- if not (regexMatch "^[a-z0-9]([-a-z0-9]*[a-z0-9])?$" $name) -}}
{{- fail (printf "The %s Service name override must render to a non-empty DNS label" .suffix) -}}
{{- end -}}
{{- else -}}
{{- $name = include "apisix.suffixedName" (dict "context" $ctx "suffix" .suffix) -}}
{{- end -}}
{{- $_ := set $root $cacheKey $name -}}
{{- end -}}
{{- get $root $cacheKey -}}
{{- end -}}

{{- define "apisix.service.adminName" -}}
{{- include "apisix.service.name" (dict "context" . "override" .Values.apisix.admin.serviceName "component" "control-plane" "suffix" "admin" "template" "service-admin") -}}
{{- end -}}

{{- define "apisix.service.controlName" -}}
{{- include "apisix.service.name" (dict "context" . "override" .Values.control.service.name "component" "control-plane" "suffix" "control" "template" "service-control") -}}
{{- end -}}

{{- define "apisix.service.metricsName" -}}
{{- include "apisix.service.name" (dict "context" . "override" .Values.apisix.prometheus.serviceName "component" "data-plane" "suffix" "prometheus-metrics" "template" "service-metrics") -}}
{{- end -}}

{{- define "apisix.service.gatewayName" -}}
{{- $gateway := .Values.service.gateway | default dict -}}
{{- include "apisix.service.name" (dict "context" . "override" $gateway.name "component" "data-plane" "suffix" "gateway" "template" "service-gateway") -}}
{{- end -}}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "apisix.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "apisix.labels" -}}
helm.sh/chart: {{ include "apisix.chart" . }}
{{ include "apisix.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "apisix.selectorLabels" -}}
{{- if .Values.service.labelsOverride }}
{{- tpl (.Values.service.labelsOverride | toYaml) . }}
{{- else }}
app.kubernetes.io/name: {{ include "apisix.name" . }}
{{- if .componentName }}
{{- /* Helm release names are lowercase, so this cannot match a legacy instance. */}}
app.kubernetes.io/instance: Composed-{{ include "apisix.fullname" . }}
{{- else }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}
{{- end }}
{{- if .componentName }}
app.kubernetes.io/component: {{ .componentName }}
{{- end }}
{{- end }}

{{/*
Create the name of the service account to use
*/}}
{{- define "apisix.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "apisix.baseFullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/* Return the replica count for the selected component. */}}
{{- define "apisix.replicaCount" -}}
{{- if eq .componentName "control-plane" -}}
{{- $plane := include "apisix.deployment.planeConfig" (dict "context" . "name" "controlPlane") | fromYaml -}}{{ $plane.replicaCount }}
{{- else if eq .componentName "data-plane" -}}
{{- $plane := include "apisix.deployment.planeConfig" (dict "context" . "name" "dataPlane") | fromYaml -}}{{ $plane.replicaCount }}
{{- else -}}{{ .Values.replicaCount }}{{- end -}}
{{- end -}}

{{/*
Renders a value that contains template.
Usage:
{{ include "apisix.tplvalues.render" ( dict "value" .Values.path.to.the.Value "context" $) }}
*/}}
{{- define "apisix.tplvalues.render" -}}
    {{- if typeIs "string" .value }}
        {{- tpl .value .context }}
    {{- else }}
        {{- tpl (.value | toYaml) .context }}
    {{- end }}
{{- end -}}

{{- define "apisix.basePluginAttrs" -}}
{{- if .Values.apisix.prometheus.enabled }}
prometheus:
  export_addr:
    ip: 0.0.0.0
    port: {{ .Values.apisix.prometheus.containerPort }}
  export_uri: {{ .Values.apisix.prometheus.path }}
  metric_prefix: {{ .Values.apisix.prometheus.metricPrefix }}
{{- end }}
{{- if .Values.apisix.customPlugins.enabled }}
{{- range $plugin := .Values.apisix.customPlugins.plugins }}
{{- if $plugin.attrs }}
{{ $plugin.name | trim | quote }}: {{- $plugin.attrs | toYaml | nindent 2 }}
{{- end }}
{{- end }}
{{- end }}
{{- end -}}

{{- define "apisix.pluginAttrs" -}}
{{- merge .Values.apisix.pluginAttrs (include "apisix.basePluginAttrs" . | fromYaml) | toYaml -}}
{{- end -}}

{{/* Keep the legacy hostname for existing releases and resolve the dependency's
     actual Service name for composed planes. */}}
{{- define "apisix.etcd.serviceHost" -}}
{{- if .Values.etcd.fullnameOverride -}}
{{- .Values.etcd.fullnameOverride -}}
{{- else -}}
{{- $serviceName := printf "%s-etcd" .Release.Name -}}
{{- if .componentName -}}
{{- $serviceName = include "common.names.fullname" .Subcharts.etcd -}}
{{- end -}}
{{- printf "%s.%s.svc.%s" $serviceName .Release.Namespace .Values.etcd.clusterDomain -}}
{{- end -}}
{{- end -}}

{{/* Scheme to use while connecting etcd. */}}
{{- define "apisix.etcd.auth.scheme" -}}
{{- if .Values.etcd.auth.tls.enabled }}
{{- "https" }}
{{- else }}
{{- "http" }}
{{- end }}
{{- end }}

{{/*
Return true when etcd client certificates are configured, otherwise an empty string.
Validate the credentials used by the generated APISIX configuration.
*/}}
{{- define "apisix.etcd.tls.clientCertEnabled" -}}
{{- $tls := .Values.etcd.auth.tls -}}
{{- if and $tls.enabled (or $tls.certFilename $tls.certKeyFilename) -}}
{{- if not (and $tls.certFilename $tls.certKeyFilename) -}}
{{- fail "etcd.auth.tls.certFilename and etcd.auth.tls.certKeyFilename must be set together" -}}
{{- end -}}
{{- if not $tls.existingSecret -}}
{{- fail "etcd.auth.tls.existingSecret is required when configuring etcd client certificates" -}}
{{- end -}}
true
{{- end -}}
{{- end -}}

{{/*
Return the name of etcd password secret
*/}}
{{- define "apisix.etcd.secretName" -}}
{{- if and .Values.etcd.enabled .Values.etcd.auth.rbac.create }}
{{- include "etcd.secretName" .Subcharts.etcd }}
{{- else if .Values.externalEtcd.existingSecret }}
{{- print .Values.externalEtcd.existingSecret }}
{{- else if .Values.externalEtcd.user }}
{{- printf "etcd-%s" (include "apisix.baseFullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end -}}

{{/*
Return the password key name of etcd secret
*/}}
{{- define "apisix.etcd.secretPasswordKey" -}}
{{- if .Values.etcd.enabled }}
{{- include "etcd.secretPasswordKey" .Subcharts.etcd }}
{{- else }}
{{- print .Values.externalEtcd.secretPasswordKey }}
{{- end }}
{{- end -}}

{{/*
The label that lets pods through the NetworkPolicy of the bundled etcd:
`<etcd fullname>-client`, as the etcd chart writes it. A label key has at most
63 characters, so a longer one is shortened; "apisix.etcd.validate" makes sure
that this only happens when the NetworkPolicy does not use the label.
Call it with the context of the etcd chart.
*/}}
{{- define "apisix.etcd.clientLabel" -}}
{{- printf "%s-client" (include "common.names.fullname" . | trunc 56 | trimSuffix "-") -}}
{{- end -}}

{{/*
Fail on values for the bundled etcd that would open it to every pod, or that
its NetworkPolicy cannot handle.
*/}}
{{- define "apisix.etcd.validate" -}}
{{- if .Values.etcd.enabled -}}
{{- $etcd := .Subcharts.etcd.Values -}}
{{- /* values.yaml gives each job of the etcd chart the client label, with a key
     that the etcd chart renders. helm upgrade --reuse-values from a chart
     version before 3.0.0 renders with the default values of that version,
     which have none of these entries and leave etcd open to every pod; before
     2.12 they even turn the NetworkPolicy off, so this check does not depend
     on it. Look for the key as it is written in values.yaml. Keep that text in
     later chart versions: --reuse-values from 3.x renders with the values of the
     version it upgrades from, and a changed key would look like values of 2.x */}}
{{- $clientLabelKey := "{{ include \"apisix.etcd.clientLabel\" . }}" -}}
{{- $preUpgradeJobLabelled := hasKey (get $etcd.preUpgradeJob "podLabels" | default dict) $clientLabelKey -}}
{{- $cronJobsLabelled := or (hasKey (dig "cronjob" "podLabels" dict $etcd.disasterRecovery) $clientLabelKey) (hasKey (dig "cronjob" "podLabels" dict $etcd.defrag) $clientLabelKey) -}}
{{- $clientLabel := include "apisix.etcd.clientLabel" .Subcharts.etcd -}}
{{- if not (or $preUpgradeJobLabelled $cronJobsLabelled) -}}
{{- fail (printf "None of the podLabels of the etcd chart's jobs (etcd.preUpgradeJob, etcd.disasterRecovery.cronjob and etcd.defrag.cronjob) has the entry that this chart's values.yaml sets there for the label %s, so the values of this release probably come from an earlier chart version. helm upgrade --reuse-values does that, and so does spec.upgrade.preserveValues: true in Flux: Helm then renders with the default values of the chart version you upgrade from, which before 3.0.0 leave etcd open to every pod; adding those entries by hand does not change that, because the other defaults of that version, such as etcd.networkPolicy.allowExternal: true, still apply. Upgrade with --reset-then-reuse-values (Helm 3.14 or later) or pass your values again with -f; in Flux, set spec.upgrade.preserveValues: false. If your own values set those podLabels to null, keep the entries instead" $clientLabel) -}}
{{- end -}}
{{- if and $etcd.networkPolicy.enabled (not $etcd.networkPolicy.allowExternal) -}}
{{- /* the CronJobs need no such check: the etcd chart itself fails to render
     their podLabels when they are removed */}}
{{- if and $etcd.preUpgradeJob.enabled (not $preUpgradeJobLabelled) -}}
{{- fail (printf "etcd.preUpgradeJob.podLabels lacks the entry that this chart's values.yaml sets there for the label %s, so the pre-upgrade job of the bundled etcd could not reach etcd, and the next upgrade would fail. Keep that entry, turn the job off, or set etcd.networkPolicy.allowExternal: true" $clientLabel) -}}
{{- end -}}
{{- $label := printf "%s-client" (include "common.names.fullname" .Subcharts.etcd) -}}
{{- if gt (len $label) 63 -}}
{{- fail (printf "The NetworkPolicy of the bundled etcd admits pods labelled %s, but a label key has at most 63 characters. For a new release, use a shorter release name or etcd.fullnameOverride (APISIX does not find etcd under an etcd.nameOverride); otherwise set etcd.networkPolicy.allowExternal: true" $label) -}}
{{- end -}}
{{- if and $etcd.metrics.enabled (not $etcd.metrics.useSeparateEndpoint) -}}
{{- fail "etcd.metrics.enabled serves the metrics on the etcd client port, and the etcd chart then opens that port to every pod. Set etcd.metrics.useSeparateEndpoint: true to serve them on a port of their own, or etcd.networkPolicy.allowExternal: true" -}}
{{- end -}}
{{- if .Values.hostNetwork -}}
{{- /* only an ipBlock peer, or a rule without "from", can admit the addresses
     of the nodes; rules written as a templated string cannot be checked */}}
{{- $extraIngress := $etcd.networkPolicy.extraIngress -}}
{{- $admitsNodes := false -}}
{{- if kindIs "slice" $extraIngress -}}
{{- range $rule := $extraIngress -}}
{{- if empty (get $rule "from") -}}{{- $admitsNodes = true -}}{{- end -}}
{{- range $peer := get $rule "from" | default list -}}
{{- if hasKey $peer "ipBlock" -}}{{- $admitsNodes = true -}}{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if not $admitsNodes -}}
{{- fail "hostNetwork: true: most network plugins cannot select pods in the host network by their labels, so the NetworkPolicy of the bundled etcd would drop the connections of the APISIX pods. Add a rule to etcd.networkPolicy.extraIngress, written as a list, with an ipBlock for the addresses the nodes connect from, or set etcd.networkPolicy.allowExternal: true; on Cilium, which by default does not match nodes with ipBlock rules, use allowExternal. See \"Access to the bundled etcd\" in the README" -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Key to use to fetch admin token from secret
*/}}
{{- define "apisix.admin.credentials.secretAdminKey" -}}
{{- if .Values.apisix.admin.credentials.secretAdminKey }}
{{- .Values.apisix.admin.credentials.secretAdminKey }}
{{- else }}
{{- "admin" }}
{{- end }}
{{- end }}

{{/*
Key to use to fetch viewer token from secret
*/}}
{{- define "apisix.admin.credentials.secretViewerKey" -}}
{{- if .Values.apisix.admin.credentials.secretViewerKey }}
{{- .Values.apisix.admin.credentials.secretViewerKey }}
{{- else }}
{{- "viewer" }}
{{- end }}
{{- end }}

{{/*
Publicly known Admin API keys that chart versions before 3.0.0 used as
defaults. The chart rejects them wherever it can see a configured key.
*/}}
{{- define "apisix.admin.credentials.publicDefaults" -}}
edd1c9f034335f136f87ad84b625c8f1 4054f7cf07e344346cd3f287985e76a2
{{- end -}}

{{/*
Returns "true" when this release renders Admin API keys: only the
traditional and control_plane roles have an Admin API, and
apisix.fullCustomConfig replaces the rendered configuration.
*/}}
{{- define "apisix.admin.credentials.enabled" -}}
{{- if and (ne (include "apisix.deployment.role" .) "data_plane") (not .Values.apisix.fullCustomConfig.enabled) -}}
true
{{- end -}}
{{- end -}}

{{/*
Name of the Secret that holds the keys the chart generates.
*/}}
{{- define "apisix.admin.credentials.generatedSecretName" -}}
{{- printf "%s-admin-credentials" (include "apisix.baseFullname" .) -}}
{{- end -}}

{{/*
Where a key comes from. Call with (dict "role" "admin|viewer" "context" $).
  secret     the Secret named in apisix.admin.credentials.secretName
  inline     the value of apisix.admin.credentials.<role>
  generated  the Secret the chart generates (the value is empty)
*/}}
{{- define "apisix.admin.credentials.source" -}}
{{- $c := .context.Values.apisix.admin.credentials -}}
{{- if $c.secretName -}}
secret
{{- else if index $c .role -}}
inline
{{- else -}}
generated
{{- end -}}
{{- end -}}

{{/*
Returns "true" when the chart generates at least one key.
*/}}
{{- define "apisix.admin.credentials.generated" -}}
{{- if include "apisix.admin.credentials.enabled" . -}}
{{- range $role := list "admin" "viewer" -}}
{{- if eq (include "apisix.admin.credentials.source" (dict "role" $role "context" $)) "generated" -}}
true
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Data of the generated Secret, as YAML. A key already stored in the Secret is
kept, so helm upgrade never changes it; a stored key that is one of the public
defaults fails the release. A missing key is generated on
install. On upgrade a missing key fails the release instead: generating a new
one would cut off every Admin API client, and the usual cause is a release
installed with a chart version that used the public default keys.
lookup returns nothing when the chart is rendered without access to the
cluster (helm template, client-side --dry-run, Argo CD), so a new key is
generated on every such render; those setups need
apisix.admin.credentials.secretName.
*/}}
{{- define "apisix.admin.credentials.generatedData" -}}
{{- $name := include "apisix.admin.credentials.generatedSecretName" . -}}
{{- $existing := (lookup "v1" "Secret" .Release.Namespace $name).data | default dict -}}
{{- $public := splitList " " (include "apisix.admin.credentials.publicDefaults" .) -}}
{{- $data := dict -}}
{{- range $role := list "admin" "viewer" -}}
{{- if eq (include "apisix.admin.credentials.source" (dict "role" $role "context" $)) "generated" -}}
{{- $current := "" -}}
{{- if hasKey $existing $role -}}
{{- $current = index $existing $role | b64dec -}}
{{- end -}}
{{- if has $current $public -}}
{{- fail (printf "\nADMIN KEY ERROR: the %s key in the Secret %s/%s is a publicly known default key. Store a different key in the Secret." $role $.Release.Namespace $name) -}}
{{- else if $current -}}
{{- $_ := set $data $role (index $existing $role) -}}
{{- else if and $.Release.IsUpgrade $.Values.apisix.admin.enabled (include "apisix.lookupAvailable" $) -}}
{{- fail (printf "\nADMIN KEY ERROR: the Secret %s/%s does not contain the %s key that this chart generates, so this upgrade would replace the key and cut off every Admin API client.\nThis happens when the release was installed with a chart version before 3.0.0, when it took its keys from apisix.admin.credentials or had no Admin API before, or when the key or the Secret was deleted.\nSet the keys and upgrade again, with one of:\n  --set apisix.admin.credentials.admin=<key> --set apisix.admin.credentials.viewer=<key>\n  --set apisix.admin.credentials.secretName=<a Secret with the keys \"admin\" and \"viewer\">\nUse the keys your Admin API clients already have to keep them working; a release that used the public default keys of earlier chart versions needs new ones. The bundled ingress controller picks up the admin key automatically. To let the chart manage existing keys instead, see \"Admin API keys\" in the chart README." $.Release.Namespace $name $role) -}}
{{- else -}}
{{- $_ := set $data $role (randAlphaNum 32 | b64enc) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- toYaml $data -}}
{{- end -}}

{{/*
Returns "true" when chart versions before 3.0.0, which rendered keys unquoted,
would have read the key differently: YAML dropped leading and trailing spaces,
tabs and line breaks (for example the newline at the end of a file passed with
--set-file), the quotes around a key that starts with one, and a " #" with
everything after it. The key is now used exactly as given, so such a key would
silently differ from the one clients send.
*/}}
{{- define "apisix.admin.credentials.ambiguous" -}}
{{- if or (ne . (trimAll " \t\r\n" .)) (regexMatch "^[\"']|[ \t]#" .) -}}
true
{{- end -}}
{{- end -}}

{{/*
Returns "true" when lookup reads the cluster. A real upgrade normally finds the
ConfigMap kube-root-ca.crt (published into every namespace since Kubernetes
1.20, unless that controller is turned off), this release's own ConfigMap, or
Helm's record of the previous revision (Secret or ConfigMap storage driver).
None of them is found when Helm renders without the cluster: helm template
(also with --is-upgrade), helm upgrade --dry-run=client, and helm diff on
Helm 3. The upgrade check needs this: without it, such previews would fail with
an error that asks for new keys.
*/}}
{{- define "apisix.lookupAvailable" -}}
{{- $ns := .Release.Namespace -}}
{{- $previous := printf "sh.helm.release.v1.%s.v%d" .Release.Name (sub (int .Release.Revision) 1) -}}
{{- if or (lookup "v1" "ConfigMap" $ns "kube-root-ca.crt") (lookup "v1" "ConfigMap" $ns (include "apisix.fullname" .)) (lookup "v1" "Secret" $ns $previous) (lookup "v1" "ConfigMap" $ns $previous) -}}
true
{{- end -}}
{{- end -}}

{{/*
Fails when a configured key is one of the publicly known defaults: in
apisix.admin.credentials, in apisix.fullCustomConfig.config, or in the Secret
named by apisix.admin.credentials.secretName. That Secret is checked only when
it can be read (lookup returns nothing under helm template).
*/}}
{{- define "apisix.admin.credentials.validate" -}}
{{- $c := .Values.apisix.admin.credentials -}}
{{- $public := splitList " " (include "apisix.admin.credentials.publicDefaults" .) -}}
{{- if .Values.apisix.fullCustomConfig.enabled -}}
{{- /* the ConfigMap renders this config with tpl, so check the rendered text */ -}}
{{- $rendered := include "apisix.tplvalues.render" (dict "value" .Values.apisix.fullCustomConfig.config "context" .) -}}
{{- range $key := $public -}}
{{- if contains $key $rendered -}}
{{- fail "\nADMIN KEY ERROR: apisix.fullCustomConfig.config contains a publicly known default Admin API key. Use a different key." -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if $c.secretName -}}
{{- $secret := (lookup "v1" "Secret" .Release.Namespace $c.secretName).data | default dict -}}
{{- $fields := dict "admin" (include "apisix.admin.credentials.secretAdminKey" .) "viewer" (include "apisix.admin.credentials.secretViewerKey" .) -}}
{{- range $role, $field := $fields -}}
{{- if and (hasKey $secret $field) (has (index $secret $field | b64dec) $public) -}}
{{- fail (printf "\nADMIN KEY ERROR: the %s key in the Secret %s (field %q) is a publicly known default key. Store a different key in the Secret." $role $c.secretName $field) -}}
{{- end -}}
{{- end -}}
{{- else if include "apisix.admin.credentials.enabled" . -}}
{{- range $role := list "admin" "viewer" -}}
{{- $key := toString (index $c $role) -}}
{{- if has $key $public -}}
{{- fail (printf "\nADMIN KEY ERROR: apisix.admin.credentials.%s is a publicly known default key. Set a different key, or leave it empty to let the chart generate one." $role) -}}
{{- else if and (index $c $role) (include "apisix.admin.credentials.ambiguous" $key) -}}
{{- fail (printf "\nADMIN KEY ERROR: apisix.admin.credentials.%s starts or ends with whitespace, starts with a quote, or contains a space followed by #. Chart versions before 3.0.0 dropped these parts of the key; this version uses the key exactly as given, so clients would no longer match it. Remove them (a file passed with --set-file must not end with a newline)." $role) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Name of the GatewayProxy that the bundled controller's IngressClass references
(ingress-controller.gatewayProxy.name, rendered once in the controller chart's
context). Both charts reuse that name. Empty when the user sets it to "".
*/}}
{{- define "apisix.ingressController.gatewayProxy.name" -}}
{{- include "apisix-ingress-controller-manager.configuredGatewayProxyName" (index .Subcharts "ingress-controller") -}}
{{- end -}}

{{/*
Returns "true" when the apisix chart creates the GatewayProxy for the bundled
ingress controller: the controller is enabled, the controller chart is not
asked to create its own (gatewayProxy.createDefault), the IngressClass
references a GatewayProxy, and this release has an Admin API.
*/}}
{{- define "apisix.ingressController.gatewayProxy.enabled" -}}
{{- $ic := index .Values "ingress-controller" -}}
{{- if and $ic.enabled (not $ic.gatewayProxy.createDefault) (include "apisix.ingressController.gatewayProxy.name" .) .Values.apisix.admin.enabled (include "apisix.admin.credentials.enabled" .) -}}
true
{{- end -}}
{{- end -}}

{{/*
Checks the bundled ingress controller's GatewayProxy.
With gatewayProxy.createDefault, the controller chart creates the GatewayProxy:
it needs an admin key that is not a public default. When it targets this
release's Admin API Service <fullname>-admin (through service.name or
apisix.adminService.name, or endpoints that name that Service), the release
needs an Admin API, and the key must come from where APISIX takes it unless
fullCustomConfig hides it. A release with its own Admin API that falls back to
the default name apisix-admin, which is not its Service, is misconfigured;
a data-plane release may point at a control plane's apisix-admin. Without
this check the controller cannot reach the Admin API and APISIX never becomes
ready (apache/apisix-helm-chart#908).
Without createDefault, this chart creates the GatewayProxy, which needs an
Admin API in this release; otherwise the IngressClass would reference a
GatewayProxy that does not exist.
*/}}
{{- define "apisix.ingressController.validate" -}}
{{- $ic := index .Values "ingress-controller" -}}
{{- if $ic.enabled -}}
{{- $gp := $ic.gatewayProxy -}}
{{- if $gp.createDefault -}}
{{- $adminKey := $gp.provider.controlPlane.auth.adminKey -}}
{{- $public := splitList " " (include "apisix.admin.credentials.publicDefaults" .) -}}
{{- if not $adminKey.valueFrom -}}
{{- if not $adminKey.value -}}
{{- fail "\nINGRESS CONTROLLER ERROR: ingress-controller.gatewayProxy.createDefault is true, but no admin key is set for the GatewayProxy it creates.\nRemove ingress-controller.gatewayProxy.createDefault to let the apisix chart create the GatewayProxy with this release's key, or set ingress-controller.gatewayProxy.provider.controlPlane.auth.adminKey." -}}
{{- else if has (toString $adminKey.value) $public -}}
{{- fail "\nINGRESS CONTROLLER ERROR: ingress-controller.gatewayProxy.provider.controlPlane.auth.adminKey.value is a publicly known default key. Use a different key." -}}
{{- else if ne (toString $adminKey.value) (trimAll " \t\r\n" (toString $adminKey.value)) -}}
{{- fail "\nINGRESS CONTROLLER ERROR: ingress-controller.gatewayProxy.provider.controlPlane.auth.adminKey.value starts or ends with whitespace, which would become part of the key. Remove it (a file passed with --set-file must not end with a newline)." -}}
{{- end -}}
{{- end -}}
{{- $cp := $gp.provider.controlPlane -}}
{{- /* the Service the controller chart's gatewayproxy.yaml uses when there are no endpoints */ -}}
{{- $localService := include "apisix.service.adminName" . -}}
{{- $explicitService := ($cp.service | default dict).name | default "" | toString -}}
{{- $fallbackService := (($ic.apisix | default dict).adminService | default dict).name | default "" | toString -}}
{{- $service := default $fallbackService $explicitService -}}
{{- $targetsLocal := false -}}
{{- if $cp.endpoints -}}
{{- /* <service>, <service>.<namespace>, <service>.<namespace>.svc[.<cluster domain>], optional trailing dot */ -}}
{{- $localHost := printf "^%s(\\.%s(\\.svc(\\.[a-z0-9.-]+)?)?)?\\.?$" (regexQuoteMeta $localService) (regexQuoteMeta .Release.Namespace) -}}
{{- range $endpoint := $cp.endpoints -}}
{{- $url := toString $endpoint | trim -}}
{{- $host := regexReplaceAll "^[A-Za-z][A-Za-z0-9+.-]*://([^@/?#]*@)?([^:/?#]*).*$" $url "${2}" -}}
{{- if and (ne $host $url) (regexMatch $localHost (lower $host)) -}}
{{- $targetsLocal = true -}}
{{- end -}}
{{- end -}}
{{- else -}}
{{- $targetsLocal = eq $service $localService -}}
{{- end -}}
{{- $hasAdminApi := and .Values.apisix.admin.enabled (ne (include "apisix.deployment.role" .) "data_plane") -}}
{{- if $targetsLocal -}}
{{- if not $hasAdminApi -}}
{{- fail (printf "\nINGRESS CONTROLLER ERROR: the GatewayProxy that ingress-controller.gatewayProxy.createDefault creates targets %s, the Admin API Service of this release, but this release has no Admin API.\nPoint it at your control plane with ingress-controller.gatewayProxy.provider.controlPlane.endpoints or service.name, or remove createDefault." $localService) -}}
{{- end -}}
{{- if include "apisix.admin.credentials.enabled" . -}}
{{- /* with fullCustomConfig the chart cannot see the key APISIX uses */ -}}
{{- $source := include "apisix.admin.credentials.source" (dict "role" "admin" "context" .) -}}
{{- $match := false -}}
{{- if eq $source "inline" -}}
{{- $match = and (not $adminKey.valueFrom) (eq (toString $adminKey.value) (toString .Values.apisix.admin.credentials.admin)) -}}
{{- else -}}
{{- $ref := ($adminKey.valueFrom | default dict).secretKeyRef | default dict -}}
{{- $expectedName := ternary .Values.apisix.admin.credentials.secretName (include "apisix.admin.credentials.generatedSecretName" .) (eq $source "secret") -}}
{{- $expectedKey := ternary (include "apisix.admin.credentials.secretAdminKey" .) "admin" (eq $source "secret") -}}
{{- $match = and (eq (toString $ref.name) $expectedName) (eq (toString $ref.key) $expectedKey) -}}
{{- end -}}
{{- if not $match -}}
{{- fail "\nINGRESS CONTROLLER ERROR: ingress-controller.gatewayProxy.createDefault is true, but the GatewayProxy that it creates would not use the Admin API key of this release, so the controller could not reach APISIX.\nRemove ingress-controller.gatewayProxy.createDefault: the apisix chart creates the GatewayProxy and gives it the right key.\nTo keep managing the GatewayProxy yourself, set ingress-controller.gatewayProxy.provider.controlPlane.auth.adminKey to the same key as apisix.admin.credentials: the same value, or a secretKeyRef to the same Secret and field." -}}
{{- end -}}
{{- end -}}
{{- else if and (not $cp.endpoints) (not $explicitService) (eq $fallbackService "apisix-admin") $hasAdminApi (include "apisix.admin.credentials.enabled" .) -}}
{{- /* this release has its own Admin API, but the controller would fall back to the chart default Service name */ -}}
{{- fail (printf "\nINGRESS CONTROLLER ERROR: the GatewayProxy that ingress-controller.gatewayProxy.createDefault creates would use the Service %s (the controller chart's default), but the Admin API Service of this release is %s.\nRemove createDefault to let the apisix chart create the GatewayProxy, or set ingress-controller.gatewayProxy.provider.controlPlane.service.name." $service $localService) -}}
{{- end -}}
{{- else if and (include "apisix.ingressController.gatewayProxy.name" .) (not (include "apisix.ingressController.gatewayProxy.enabled" .)) -}}
{{- fail (printf "\nINGRESS CONTROLLER ERROR: the bundled ingress controller's IngressClass references the GatewayProxy %s, but this release cannot create it because it has no Admin API (data_plane role, apisix.fullCustomConfig, or apisix.admin.enabled=false).\nSet ingress-controller.gatewayProxy.createDefault=true with the Admin API endpoints and key of your control plane, set ingress-controller.gatewayProxy.name=\"\" to leave the IngressClass without a GatewayProxy, or disable the controller." (include "apisix.ingressController.gatewayProxy.name" .)) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* The status listener was previously created only for API-driven standalone. */}}
{{- define "apisix.status.legacyListener" -}}
{{- $deployment := get (index .Values.apisix) "deployment" | default dict -}}
{{- $traditional := get $deployment "role_traditional" | default dict -}}
{{- if and (eq (include "apisix.deployment.role" .) "traditional") (eq (default "etcd" (get $traditional "config_provider")) "yaml") }}true{{ end -}}
{{- end -}}

{{/* Detect collisions with configured TCP listeners before adding a status port. */}}
{{- define "apisix.status.portConflict" -}}
{{- $port := int (default 7085 ((.Values.apisix.status | default dict).port)) -}}
{{- $role := include "apisix.deployment.role" . -}}
{{- $ports := list .Values.apisix.proxyProtocol.listenHttpPort .Values.apisix.proxyProtocol.listenHttpsPort -}}
{{- if ne $role "control_plane" -}}{{- $ports = append $ports .Values.service.http.containerPort -}}{{- end -}}
{{- if and .Values.apisix.admin.enabled (ne $role "data_plane") -}}{{- $ports = append $ports .Values.apisix.admin.port -}}{{- end -}}
{{- if .Values.control.enabled -}}{{- $ports = append $ports (default 9090 .Values.control.service.port) -}}{{- end -}}
{{- if .Values.apisix.prometheus.enabled -}}{{- $ports = append $ports .Values.apisix.prometheus.containerPort -}}{{- end -}}
{{- if .Values.apisix.ssl.enabled -}}{{- $ports = append $ports .Values.apisix.ssl.containerPort -}}{{- end -}}
{{- range concat (.Values.service.http.additionalContainerPorts | default list) (.Values.apisix.ssl.additionalContainerPorts | default list) -}}
{{- $ports = append $ports .port -}}
{{- end -}}
{{- if .Values.service.stream.enabled -}}
{{- range .Values.service.stream.tcp -}}
{{- if kindIs "map" . -}}
{{- $ports = append $ports .addr -}}
{{- else -}}
{{- $ports = append $ports . -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- range $ports -}}
{{- if eq $port (int (last (splitList ":" (toString .)))) -}}true{{- break -}}{{- end -}}
{{- end -}}
{{- end -}}

{{/* Enable new probes by default when adding the listener is safe. */}}
{{- define "apisix.status.enabled" -}}
{{- $status := .Values.apisix.status | default dict -}}
{{- if kindIs "invalid" $status.enabled -}}
{{- /* APISIX added /status and /status/ready in 3.13.0. Unknown images require opt-in. */ -}}
{{- $tag := default .Chart.AppVersion .Values.image.tag | toString -}}
{{- $version := regexFind "^v?[0-9]+[.][0-9]+[.][0-9]+" $tag -}}
{{- $digest := default "" .Values.image.digest | toString -}}
{{- $officialImage := eq (default "apache/apisix" .Values.image.repository | toString) "apache/apisix" -}}
{{- $autoDigest := or (eq $digest "") (eq $digest "auto") -}}
{{- $supportsStatus := and $officialImage $autoDigest $version (semverCompare ">=3.13.0" $version) -}}
{{- $statusIP := default "127.0.0.1" $status.ip -}}
{{- $loopback := or (hasPrefix "127." $statusIP) (has $statusIP (list "localhost" "::1" "[::1]")) -}}
{{- $canAddListener := and (not .Values.apisix.fullCustomConfig.enabled) (not .Values.hostNetwork) (not $loopback) (not (include "apisix.status.portConflict" .)) -}}
{{- if and $supportsStatus (not .Values.apisix.fullCustomConfig.enabled) (or (include "apisix.status.legacyListener" .) $canAddListener) -}}
true
{{- end -}}
{{- else if $status.enabled -}}
{{- if and (not .Values.apisix.fullCustomConfig.enabled) (include "apisix.status.portConflict" .) -}}
{{- fail "apisix.status.port conflicts with a configured APISIX listener; choose a different status port" -}}
{{- end -}}true
{{- end -}}
{{- end -}}

{{/* Preserve legacy readiness for existing configurations when auto mode cannot add probes. */}}
{{- define "apisix.status.legacyProbes" -}}
{{- if and (kindIs "invalid" (.Values.apisix.status | default dict).enabled) (not (include "apisix.status.enabled" .)) }}true{{ end -}}
{{- end -}}

{{/*
The deployment role APISIX runs with. mode "standalone" is file-driven
standalone: rules come from the mounted apisix.yaml, which APISIX reads as a
data plane with the yaml config provider. With the default traditional role on
the etcd provider that combination could never start (no etcd is configured in
standalone mode), so it is rendered as a data plane. A traditional role on the
yaml provider (API-driven standalone) is kept as configured; a control plane
needs etcd and cannot run standalone.
*/}}
{{- define "apisix.deployment.composed" -}}
{{- $apisix := index .Values "apisix" | default dict -}}
{{- $deployment := get $apisix "deployment" | default dict -}}
{{- $composition := get $deployment "composition" | default dict -}}
{{- if and (eq (get $deployment "mode" | default "traditional") "decoupled") (get $composition "enabled" | default false) }}true{{ end -}}
{{- end -}}

{{- define "apisix.deployment.role" -}}
{{- $apisix := index .Values "apisix" | default dict -}}
{{- $deployment := get $apisix "deployment" | default dict -}}
{{- $composed := include "apisix.deployment.composed" . -}}
{{- $role := default (get $deployment "role" | default "traditional") .componentRole -}}
{{- if and $composed (not .componentRole) -}}
{{- $control := include "apisix.deployment.planeConfig" (dict "context" . "name" "controlPlane") | fromYaml -}}
{{- if $control.enabled }}{{- $role = "control_plane" }}{{- else }}{{- $role = "data_plane" }}{{- end -}}
{{- end -}}
{{- if eq (get $deployment "mode" | default "traditional") "standalone" -}}
{{- if eq $role "control_plane" -}}
{{- fail "apisix.deployment.mode \"standalone\" cannot run with apisix.deployment.role \"control_plane\": a control plane needs etcd" -}}
{{- end -}}
{{- if and (eq $role "traditional") (ne (default "etcd" (get (get $deployment "role_traditional" | default dict) "config_provider")) "yaml") -}}
{{- $role = "data_plane" -}}
{{- end -}}
{{- end -}}
{{- $role -}}
{{- end -}}

{{- define "apisix.deployment.planeConfig" -}}
{{- $defaults := dict "enabled" true "replicaCount" 1 "autoscaling" (dict) "podDisruptionBudget" (dict) -}}
{{- if eq .name "dataPlane" }}{{- $_ := set $defaults "replicaCount" 2 -}}{{- end -}}
{{- $apisix := index .context.Values "apisix" | default dict -}}
{{- $deployment := get $apisix "deployment" | default dict -}}
{{- $plane := get $deployment .name | default dict -}}
{{- mergeOverwrite $defaults (deepCopy $plane) | toYaml -}}
{{- end -}}

{{- define "apisix.renderPlanes" -}}
{{- $root := .root -}}
{{- if and (include "apisix.deployment.composed" $root) (not $root.componentName) -}}
{{- range $key, $name := dict "controlPlane" "control-plane" "dataPlane" "data-plane" -}}
{{- $plane := include "apisix.deployment.planeConfig" (dict "context" $root "name" $key) | fromYaml -}}
{{- if $plane.enabled -}}
{{- $ctx := merge (dict "componentName" $name "componentRole" (replace "-" "_" $name) "rootContext" $root) (deepCopy (omit $root "Subcharts")) -}}
{{- $_ := set $ctx "Subcharts" $root.Subcharts -}}
{{- $_ := set $ctx.Values "autoscaling" (mergeOverwrite (deepCopy $root.Values.autoscaling) (deepCopy ($plane.autoscaling | default dict))) -}}
{{- $pdb := deepCopy $root.Values.podDisruptionBudget -}}
{{- $planePdb := deepCopy ($plane.podDisruptionBudget | default dict) -}}
{{- if hasKey $planePdb "minAvailable" }}{{- $_ := unset $pdb "maxUnavailable" }}{{- end -}}
{{- if hasKey $planePdb "maxUnavailable" }}{{- $_ := unset $pdb "minAvailable" }}{{- end -}}
{{- $_ := set $ctx.Values "podDisruptionBudget" (mergeOverwrite $pdb $planePdb) -}}
{{- if eq $.template "apisix.pdb" -}}
{{- $_ := set $ctx "pdbAllowZero" (hasKey $planePdb "minAvailable") -}}
{{- end -}}
{{- $manifest := include $.template $ctx | trim -}}
{{- if $manifest }}
---
{{ $manifest }}
{{ end -}}
{{- end -}}
{{- end -}}
{{- else -}}
{{ include .template $root }}
{{- end -}}
{{- end -}}

{{/* The Admin Service is owned by the control plane in a composed release. */}}

{{/*
The config provider APISIX runs with, following the config_provider values
that configmap.yaml renders for each role.
*/}}
{{- define "apisix.deployment.configProvider" -}}
{{- $role := include "apisix.deployment.role" . -}}
{{- if eq $role "traditional" -}}
{{- $deployment := get (index .Values.apisix) "deployment" | default dict -}}
{{- $traditional := get $deployment "role_traditional" | default dict -}}
{{- default "etcd" (get $traditional "config_provider") -}}
{{- else if eq $role "data_plane" -}}
{{- eq .Values.apisix.deployment.mode "standalone" | ternary "yaml" "etcd" -}}
{{- else -}}
{{- "etcd" -}}
{{- end -}}
{{- end -}}

{{/*
The keys of the keyring that APISIX uses when none is configured. They are
published in the APISIX source code, so data encrypted with them is not
protected.
*/}}
{{- define "apisix.dataEncryption.publicKeys" -}}
{{- list "qeddd145sfvddff3" "edd1c9f0985e76a2" | toJson -}}
{{- end -}}

{{/*
Fail on apisix.dataEncryption values that cannot work. APISIX encrypts with the
first key of the keyring, so that key must not be a public one. The public keys
may follow it, so that data encrypted with them can still be decrypted.
*/}}
{{- define "apisix.dataEncryption.validate" -}}
{{- $encryption := mergeOverwrite (dict "enableEncryptFields" true "secretKeys" (list "key1")) (.Values.apisix.dataEncryption | default dict) -}}
{{- if and $encryption.secretName $encryption.keyring -}}
{{- fail "apisix.dataEncryption: set either keyring or secretName, not both" -}}
{{- end -}}
{{- if and $encryption.secretName (not $encryption.secretKeys) -}}
{{- fail "apisix.dataEncryption.secretKeys must list the keys of the Secret that hold the keyring" -}}
{{- end -}}
{{- if and $encryption.keyring .Values.apisix.fullCustomConfig.enabled -}}
{{- fail "apisix.dataEncryption.keyring is not used with apisix.fullCustomConfig: set data_encryption in apisix.fullCustomConfig.config, or use secretName and refer to the APISIX_DATA_ENCRYPTION_KEY_<n> variables there" -}}
{{- end -}}
{{- if and $encryption.keyring (not (kindIs "slice" $encryption.keyring)) -}}
{{- fail "apisix.dataEncryption.keyring must be a list of keys" -}}
{{- end -}}
{{- range $index, $key := $encryption.keyring -}}
{{- if not (kindIs "string" $key) -}}
{{- fail (printf "apisix.dataEncryption.keyring: entry %d is not a string. Quote it, so that YAML keeps the key exactly as written" (add1 $index)) -}}
{{- end -}}
{{- if not (has (len $key) (list 16 32)) -}}
{{- fail (printf "apisix.dataEncryption.keyring: entry %d is %d bytes long; APISIX accepts keys of 16 or 32 bytes" (add1 $index) (len $key)) -}}
{{- end -}}
{{- end -}}
{{- if and $encryption.keyring (has (first $encryption.keyring) (include "apisix.dataEncryption.publicKeys" . | fromJsonArray)) -}}
{{- fail "apisix.dataEncryption.keyring: the first key, which APISIX encrypts with, is one of the built-in keys of APISIX. They are public and do not protect the data. Put a new key first; you can keep the built-in keys after it to decrypt the data stored so far" -}}
{{- end -}}
{{- end -}}
