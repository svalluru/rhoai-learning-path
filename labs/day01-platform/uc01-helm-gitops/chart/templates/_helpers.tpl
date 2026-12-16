{{- define "rhoai.labels" -}}
app.kubernetes.io/part-of: rhoai-addons
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "rhoai.wave" -}}
argocd.argoproj.io/sync-wave: {{ . | quote }}
{{- end -}}

{{/* Annotations for CRs whose CRD is installed by an operator in an earlier wave. */}}
{{- define "rhoai.crAnnotations" -}}
argocd.argoproj.io/sync-wave: {{ . | quote }}
argocd.argoproj.io/sync-options: SkipDryRunOnMissingResource=true
{{- end -}}
