{{- define "jhdash.fullname" -}}
{{- default (printf "%s-jupyterhub-dashboard" .Release.Name) .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "jhdash.labels" -}}
app.kubernetes.io/name: jupyterhub-dashboard
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "jhdash.selectorLabels" -}}
app.kubernetes.io/name: jupyterhub-dashboard
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "jhdash.tokenKey" -}}
{{- default (printf "hub.services.%s.apiToken" .Values.hub.serviceName) .Values.hub.tokenSecret.key -}}
{{- end -}}

{{- define "jhdash.baseUrl" -}}
{{- $b := trimAll "/" .Values.hub.baseUrl -}}
{{- if $b }}/{{ $b }}/{{ else }}/{{ end -}}
{{- end -}}

{{- define "jhdash.image" -}}
{{- if .Values.image.digest -}}
{{ .Values.image.repository }}@{{ .Values.image.digest }}
{{- else -}}
{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}
{{- end -}}
{{- end -}}

{{- define "jhdash.cookieSecretName" -}}
{{- .Values.cookieSecret.existingSecret | default (include "jhdash.fullname" .) -}}
{{- end -}}
