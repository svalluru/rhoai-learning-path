{{- define "pa.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}{{ .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else -}}{{ printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" }}{{- end -}}
{{- end -}}

{{- define "pa.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/part-of: rhoai-prod-app
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "pa.selector" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: api
{{- end -}}

{{- define "pa.secretName" -}}
{{- default (printf "%s-secrets" (include "pa.fullname" .)) .Values.existingSecret -}}
{{- end -}}

{{- define "pa.securityContext" -}}
allowPrivilegeEscalation: false
runAsNonRoot: true
capabilities: {drop: [ALL]}
seccompProfile: {type: RuntimeDefault}
{{- end -}}

{{/* When the chart's own Postgres is enabled, build APP_PG_DSN from its Secret so it also works
     with existingSecret. env wins over envFrom; $(PG_PASSWORD) is expanded by the kubelet. */}}
{{- define "pa.pgEnv" -}}
{{- if .Values.postgres.enabled }}
- name: PG_PASSWORD
  valueFrom: {secretKeyRef: {name: {{ include "pa.fullname" . }}-postgres, key: POSTGRESQL_PASSWORD}}
- name: APP_PG_DSN
  value: {{ printf "postgresql://%s:$(PG_PASSWORD)@%s-postgres:5432/%s" .Values.postgres.user (include "pa.fullname" .) .Values.postgres.database | quote }}
{{- end }}
{{- end -}}
