{{/* The release name is the service name, so two services never collide. */}}
{{- define "api-service.name" -}}
{{- default .Release.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Backstage owners look like "group:default/team-a", which is not a valid label. */}}
{{- define "api-service.ownerLabel" -}}
{{- .Values.owner | splitList "/" | last | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "api-service.selectorLabels" -}}
app.kubernetes.io/name: {{ include "api-service.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "api-service.labels" -}}
{{ include "api-service.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
platform/owner: {{ include "api-service.ownerLabel" . | quote }}
platform/tier: {{ .Values.tier }}
{{- end -}}
