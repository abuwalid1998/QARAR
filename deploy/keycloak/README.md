# Keycloak realm for QARAR (DEV / SIT)

`realm-qarar.json` creates the `qarar` realm:

* realm roles `qarar-analyst`, `qarar-data_steward`, `qarar-approver`, `qarar-validator`, `qarar-auditor`, `qarar-admin`
* public client `qarar-web`: Authorization Code + PKCE (S256) only, no implicit or password grants
* client scope `qarar`, which adds the `qarar-api` audience, the `qarar_institutions` claim (ABAC scope) and `amr`
* demo users with temporary passwords. The approver must enrol OTP, because QARAR refuses approvals
  from tokens without a second factor.

Start it with the API in OIDC mode:

```bash
docker compose --profile sso up --build
```

Production federates this realm to the client IdP (AD/LDAP, SAML or OIDC), and step-up authentication for
approvers is configured there.
