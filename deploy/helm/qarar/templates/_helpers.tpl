{{- define "qarar.fullname" -}}{{ printf "%s" .Release.Name | trunc 63 | trimSuffix "-" }}{{- end -}}
{{- define "qarar.labels" -}}
app.kubernetes.io/name: qarar
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}
{{- define "qarar.image" -}}{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}{{- end -}}
{{- define "qarar.env" -}}
- { name: QARAR_EDITION, value: {{ .Values.edition | quote }} }
- { name: QARAR_AUTH_MODE, value: {{ ternary "oidc" "dev" .Values.oidc.enabled | quote }} }
- { name: QARAR_OIDC_ISSUER, value: {{ .Values.oidc.issuer | quote }} }
- { name: QARAR_OIDC_AUDIENCE, value: {{ .Values.oidc.audience | quote }} }
- { name: QARAR_OIDC_CLIENT_ID, value: {{ .Values.oidc.clientId | quote }} }
- { name: QARAR_OIDC_JWKS_URL, value: {{ .Values.oidc.jwksUrl | quote }} }
- { name: QARAR_TIMEZONE, value: {{ .Values.config.timezone | quote }} }
- { name: QARAR_WEEKEND, value: {{ .Values.config.weekend | quote }} }
- { name: QARAR_PAYMENT_HOURS, value: {{ .Values.config.paymentHours | quote }} }
- { name: QARAR_PUBLIC_URL, value: {{ .Values.config.publicUrl | quote }} }
- { name: QARAR_SMTP_HOST, value: {{ .Values.config.smtpHost | quote }} }
- { name: QARAR_SMTP_FROM, value: {{ .Values.config.smtpFrom | quote }} }
- { name: QARAR_LLM_BASE_URL, value: {{ .Values.config.llmBaseUrl | quote }} }
- { name: QARAR_SNAPSHOT_DIR, value: /data/snapshots }
- { name: HOME, value: /tmp }                 # read-only root filesystem: caches (fontconfig) go to the tmp volume
- { name: XDG_CACHE_HOME, value: /tmp/.cache }
- { name: QARAR_CORS_ORIGINS, value: {{ .Values.config.publicUrl | quote }} }
- name: QARAR_DATABASE_URL
  valueFrom: { secretKeyRef: { name: {{ .Values.existingSecret }}, key: database-url } }
- name: QARAR_PSEUDONYM_KEY
  valueFrom: { secretKeyRef: { name: {{ .Values.existingSecret }}, key: pseudonym-key } }
{{- end -}}
