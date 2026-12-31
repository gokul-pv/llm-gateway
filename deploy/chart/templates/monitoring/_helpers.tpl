{{- define "monitoring-meta" -}}
name: {{ index . 1 }}
namespace: {{ (index . 0).Values.monitoring.namespace }}
labels: { app.kubernetes.io/name: {{ index . 1 }} }
{{- end }}

{{/* The same limits as for our own programs. Usage: include "monitoring-pod-security" <number of the user> */}}
{{- define "monitoring-pod-security" -}}
enableServiceLinks: false
securityContext:
  runAsNonRoot: true
  runAsUser: {{ . }}
  runAsGroup: {{ . }}
  fsGroup: {{ . }}
  seccompProfile: { type: RuntimeDefault }
{{- end }}

{{- define "monitoring-container-security" -}}
imagePullPolicy: IfNotPresent
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: [ALL] }
{{- end }}
