{{- define "monitoring-extras.labels" -}}
app.kubernetes.io/part-of: monitoring-extras
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{/* file name without directory and extension */}}
{{- define "monitoring-extras.basename" -}}
{{- base . | trimSuffix ".json" | trimSuffix ".yaml" -}}
{{- end -}}
