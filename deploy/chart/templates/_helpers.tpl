{{- /* Just the name of the release, which no other release here has. The disks stay after an uninstall, so a name
       that two releases could end up with might hand one of them the disks of the other. */ -}}
{{- define "afterlife.name" -}}
{{- $name := .Values.fullnameOverride | default .Release.Name }}
{{- /* Looks like one of those made up below. But whoever sets a name on purpose means exactly that one. */ -}}
{{- $alike := and (not .Values.fullnameOverride) (regexMatch "-[0-9a-f]{8}$" $name) }}
{{- /* Nodes are called <this>--<node>. With no "--" in here, that can never be what another release is called.
       And with the longest name of a node it makes 52 characters, all that Kubernetes has room for. */ -}}
{{- if or (gt (len $name) 26) (contains "--" $name) (contains "." $name) $alike }}
{{- printf "%s-%s" (regexReplaceAll "[^a-z0-9]+" $name "-" | trunc 17 | trimSuffix "-") (sha256sum $name | trunc 8) }}
{{- else }}
{{- $name }}
{{- end }}
{{- end }}

{{- /* What Prometheus calls this vault. It tells two releases apart, so that each is missed when it is gone. */ -}}
{{- define "afterlife.job" -}}
{{ .Release.Namespace }}/{{ include "afterlife.name" . }}
{{- end }}

{{- define "afterlife.metricsSecret" -}}
{{ .Values.metrics.tokenSecret | default (printf "%s-metrics" (include "afterlife.name" .)) }}
{{- end }}

{{- define "afterlife.selector" -}}
app.kubernetes.io/name: afterlife
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "afterlife.labels" -}}
{{ include "afterlife.selector" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end }}

{{- define "afterlife.nodeSecrets" -}}
{{ .Values.nodeSecrets | default (printf "%s-nodes" (include "afterlife.name" .)) }}
{{- end }}

{{- /* The strictest set of rules Kubernetes knows, "restricted". */ -}}
{{- define "afterlife.podSecurity" -}}
automountServiceAccountToken: false
enableServiceLinks: false
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  fsGroup: 10001
  fsGroupChangePolicy: OnRootMismatch
  seccompProfile: { type: RuntimeDefault }
{{- with .Values.images.pullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{- define "afterlife.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: [ALL] }
{{- end }}

{{- define "afterlife.disk" -}}
- metadata: { name: data }
  spec:
    accessModes: [ReadWriteOnce]
    {{- with .storageClass }}
    storageClassName: {{ . }}
    {{- end }}
    resources: { requests: { storage: {{ .size }} } }
{{- end }}
