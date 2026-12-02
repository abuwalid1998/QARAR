# Helm chart

`qarar/` deploys the API with the bundled UI (`api`, 2 replicas) and a single `scheduler` pod that fires scheduled runs and
sends e-mail. Both share one snapshot volume (ReadWriteMany). The chart expects:

* PostgreSQL 16 outside the chart (Patroni HA). Its URL and the pseudonymisation key come from the secret named by
  `existingSecret`, created by Vault / External Secrets.
* Keycloak realm `qarar` (see `deploy/keycloak`), federated to the client IdP.
* An ingress controller with TLS. A default-deny NetworkPolicy permits only DNS, the database, the IdP, and,
  if configured, SMTP and the in-cluster LLM.

Pods run as non-root with a read-only root filesystem and no capabilities.

```bash
helm upgrade --install qarar deploy/helm/qarar -n qarar --create-namespace -f values-prod.yaml
```

CI runs `helm lint` and `helm template` on every push.
