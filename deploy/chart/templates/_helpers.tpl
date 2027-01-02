{{/* Labels that select the pods of one component. Usage: include "labels" (list . "gateway") */}}
{{- define "select" -}}
app.kubernetes.io/name: llm-gateway
app.kubernetes.io/component: {{ index . 1 }}
{{- end }}

{{- define "labels" -}}
{{ include "select" . }}
app.kubernetes.io/version: {{ required "set image.tag" (index . 0).Values.image.tag | quote }}
{{- end }}

{{- define "image" -}}
{{ .Values.image.repository }}:{{ required "set image.tag" .Values.image.tag }}
{{- with .Values.image.digest }}@{{ . }}{{ end }}
{{- end }}

{{/* No program of ours needs any right on its machine, or a token for Kubernetes. */}}
{{- define "pod-security" -}}
automountServiceAccountToken: false
enableServiceLinks: false
securityContext:
  runAsNonRoot: true
  runAsUser: 65532
  runAsGroup: 65532
  seccompProfile: { type: RuntimeDefault }
{{- end }}

{{- define "container-security" -}}
image: {{ include "image" . }}
imagePullPolicy: IfNotPresent
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: [ALL] }
{{- end }}

{{/* A copy listens only after it reached the database, so an open port means ready. /health also
asks the database later on. As a check for each copy it would take all of them away at once when the
database is down, and callers would lose the gateway's own clear answer (503). */}}
{{- define "probes" -}}
startupProbe:
  httpGet: { path: /health, port: http }
  periodSeconds: 2
  timeoutSeconds: 3
  failureThreshold: 30
readinessProbe:
  tcpSocket: { port: http }
  periodSeconds: 5
livenessProbe:
  tcpSocket: { port: http }
  periodSeconds: 20
  failureThreshold: 3
{{- end }}

{{- define "telemetry-env" -}}
{{- if .Values.monitoring.enabled }}
- { name: LLM_GATEWAY_METRICS_PORT, value: "9464" }
- { name: LLM_GATEWAY_TRACES_URL, value: "http://jaeger.{{ .Values.monitoring.namespace }}:4318" }
- { name: LLM_GATEWAY_VERSION, value: {{ .Values.image.tag | quote }} }
{{- end }}
{{- end }}
