# Source schemas: fields the open adapters rely on

Every adapter reads export files from disk; none calls an API. These are the fields the six
open adapters read, checked against each vendor's published documentation on 9 Dec 2026, and
the shapes the mini pack (`examples/kestrel-fin-mini`) uses. **Unconfirmed** marks anything
not found in the documentation; **Assumption** marks a choice Soldado makes where the vendor
gives no export shape (for example how an export file is wrapped). The exact fields each
mapping reads are listed in [data-manifest.md](data-manifest.md).

Credentials are stored by ID and last four characters only.

## Microsoft Entra ID (Microsoft Graph v1.0, beta where noted)

Docs: https://learn.microsoft.com/en-us/graph/api/resources/ (resources `user`, `group`,
`application`, `serviceprincipal`, `oauth2permissiongrant`, `approleassignment`,
`unifiedroleassignment`, `unifiedroleeligibilityschedule`, `signin`,
`conditionalaccesspolicy`, `conditionalaccessusers`, `directoryaudit`).

| File | Wrapper | Fields used |
|---|---|---|
| `users.json` | `{"value": [...]}` | `id`, `userPrincipalName`, `mail`, `displayName`, `department`, `accountEnabled`, `userType` (`Member`/`Guest`), `createdDateTime`, `employeeId` |
| `groups.json` | `value` | `id`, `displayName`, `securityEnabled`, `members` (Assumption: members embedded as `[{id}]`, as `$expand=members` returns) |
| `applications.json` | `value` | `id`, `appId`, `displayName`, `createdDateTime`, `signInAudience`, `tags`, `passwordCredentials[]{keyId, displayName, startDateTime, endDateTime, hint}` |
| `service_principals.json` | `value` | `id`, `appId`, `displayName`, `servicePrincipalType` (`Application`, `ManagedIdentity`, `Legacy`, `ServiceIdentity`, `SocialIdp`), `accountEnabled`, `appOwnerOrganizationId` |
| `app_owners.json` | `value` | Assumption: one row per application, `{applicationId, appId, owners: [{id, userPrincipalName}]}`, flattened from `GET /applications/{id}/owners` |
| `oauth2_permission_grants.json` | `value` | `id`, `clientId`, `consentType` (`AllPrincipals`/`Principal`), `principalId`, `resourceId`, `scope` (space-separated) |
| `app_role_assignments.json` | `value` | `id`, `appRoleId`, `createdDateTime`, `principalDisplayName`, `principalId`, `principalType` (`User`/`Group`/`ServicePrincipal`), `resourceDisplayName`, `resourceId` |
| `role_definitions.json` | `value` | `id`, `displayName`, `templateId` |
| `role_assignments.json` | `value` | `id`, `principalId`, `roleDefinitionId`, `directoryScopeId` |
| `role_eligibility_schedules.json` | `value` | `id`, `principalId`, `roleDefinitionId`, `directoryScopeId`, `memberType` (`Direct`/`Group`/`Inherited`), `status`, `scheduleInfo{startDateTime, expiration{type, endDateTime}}` |
| `signins.json` | `value` | `id`, `createdDateTime`, `userId`, `userPrincipalName`, `appId`, `appDisplayName`, `ipAddress`, `conditionalAccessStatus` (`success`/`failure`/`notApplied`), `riskLevelDuringSignIn` (`none`/`low`/`medium`/`high`/`hidden`), `location{city, countryOrRegion}`, `status{errorCode}`; **beta only**: `authenticationRequirement`, `authenticationDetails[]{authenticationMethod, succeeded}` |
| `service_principal_signins.json` | `value` | beta `signIn` with `signInEventTypes: ["servicePrincipal"]`: `id`, `createdDateTime`, `appId`, `servicePrincipalId`, `servicePrincipalName`, `resourceDisplayName`, `resourceId`, `ipAddress`, `location`, `riskLevelDuringSignIn`, `conditionalAccessStatus` |
| `conditional_access_policies.json` | `value` | `id`, `displayName`, `state` (`enabled`/`disabled`/`enabledForReportingButNotEnforced`), `conditions.users{includeUsers, excludeUsers, includeGroups, excludeGroups, includeRoles, excludeRoles}` (user and group **ids**), `conditions.applications{includeApplications}`, `grantControls{operator, builtInControls}` |
| `directory_audits.json` | `value` | `id`, `activityDateTime`, `activityDisplayName` (`Disable account`), `category`, `targetResources[]{id, userPrincipalName}` |

- **Unconfirmed:** `authenticationRequirement` value `multiFactorAuthentication` (only `singleFactorAuthentication` appears in the docs; the pack uses `multiFactorAuthentication`).
- **Unconfirmed:** Microsoft Graph application-permission `appRoleId`s in the adapter's table
  (`Files.ReadWrite.All` 75359482-378d-4052-8f01-80520e7db3cd, `Mail.ReadWrite`
  e2a3a72e-5f79-4c64-b1b1-878b674786c9, `Files.Read.All`
  01d4889c-1287-42c6-ac1f-5d1e02578ef6, `Sites.Read.All`
  332a536c-c7ef-4017-ab91-336970924f0d). The pack also writes the permission name in
  `appRoleValue` (Assumption) so the adapter does not depend on these ids.
- **Unconfirmed:** the first-party "Microsoft Cognitive Services" appId used as the
  `resourceId` of managed-identity sign-ins to Azure OpenAI.
- **Assumption:** business unit = `department`.

## Okta (Management API)

Docs: Okta management OpenAPI spec (github.com/okta/okta-management-openapi-spec,
`dist/current/management-minimal.yaml`) and
https://developer.okta.com/docs/reference/system-log-query/.

| File | Wrapper | Fields used |
|---|---|---|
| `users.json` | array | `id`, `status` (`ACTIVE`, `DEPROVISIONED`, `SUSPENDED`, …), `created`, `activated`, `statusChanged`, `lastLogin`, `profile{login, email, firstName, lastName, department}` |
| `groups.json` | array | `id`, `type`, `profile{name, description}` |
| `apps.json` | array | `id`, `name`, `label`, `status`, `signOnMode`, `created` |
| `app_assignments.json` | array | Assumption: `{appId, users: [AppUser]}`, one entry per app; AppUser: `id`, `scope` (`USER`/`GROUP`), `status`, `created`, `credentials{userName}` |
| `system_log.json` | array | LogEvent: `uuid`, `published`, `eventType`, `displayMessage`, `severity`, `actor{id, type, alternateId, displayName}`, `outcome{result, reason}`, `target[]{id, type, alternateId, displayName}` |

## OpenAI (Administration and Usage API)

Docs: https://developers.openai.com/api/reference/resources/organization/subresources/
(`users`, `projects`, `projects/subresources/api_keys`, `audit_logs`, `usage`).

| File | Wrapper | Fields used |
|---|---|---|
| `org_users.json` | `{"object": "list", "data": [...], "first_id", "last_id", "has_more"}` | `object` (`organization.user`), `id`, `name`, `email`, `role` (`owner`/`reader`), `added_at` (unix) |
| `projects.json` | list | `object` (`organization.project`), `id`, `name`, `created_at`, `archived_at`, `status` (`active`/`archived`) |
| `project_users.json` | Assumption: `{"<project id>": list}` | `object` (`organization.project.user`), `id`, `name`, `email`, `role` (`owner`/`member`), `added_at` |
| `service_accounts.json` | Assumption: `{"<project id>": list}` | `object` (`organization.project.service_account`), `id`, `name`, `role` (`owner`/`member`/`none`), `created_at` |
| `api_keys.json` | Assumption: `{"<project id>": list}` | `object` (`organization.project.api_key`), `id`, `name`, `created_at`, `last_used_at`, `redacted_value`, `owner{type (user/service_account), user{id, email, name, role}, service_account{id, name, role}}` |
| `audit_logs.json` | list | `id`, `type` (`api_key.created`, `service_account.created`, `project.created`, `user.added`), `effective_at`, `project{id, name}`, `actor{type (session/api_key), session{user{id, email}, ip_address}}`, detail object named after the type |
| `usage_completions.json` | `{"object": "page", "data": [buckets], "has_more", "next_page"}` | bucket `start_time`, `end_time`, `results[]`: `object` (`organization.usage.completions.result`), `input_tokens`, `output_tokens`, `num_model_requests`, `project_id`, `api_key_id`, `model`, `batch` |

- **Unconfirmed:** the exact `redacted_value` format; the pack uses `sk-proj-EXAMPLE...<last4>`.
- **Assumption:** usage is grouped by `project_id`, `api_key_id` and `model`
  (`group_by` query parameter); one-day buckets, one-hour buckets on the day a key starts.

## Anthropic (Admin API, Usage and Cost API)

Docs: https://platform.claude.com/docs/en/api/admin-api/ (`users`, `workspaces`,
`workspace_members`, `apikeys`, `usage-cost/get-messages-usage-report`).

| File | Wrapper | Fields used |
|---|---|---|
| `users.json` | `{"data": [...], "has_more", "first_id", "last_id"}` | `type` (`user`), `id`, `email`, `name`, `role`, `added_at` (RFC 3339) |
| `workspaces.json` | same | `type` (`workspace`), `id`, `name`, `created_at`, `archived_at` |
| `workspace_members.json` | same | `type` (`workspace_member`), `user_id`, `workspace_id`, `workspace_role` (`workspace_user`, `workspace_developer`, `workspace_admin`, `workspace_billing`, `workspace_restricted_developer`) |
| `api_keys.json` | same | `type` (`api_key`), `id`, `name`, `created_at`, `partial_key_hint`, `status` (`active`/`inactive`/`archived`/`expired`), `created_by{id, type}`, `scope{type, workspace_id}` |
| `usage_messages.json` | `{"data": [buckets], "has_more", "next_page"}` | bucket `starting_at`, `ending_at`, `results[]`: `uncached_input_tokens`, `cache_read_input_tokens`, `output_tokens`, `api_key_id`, `workspace_id`, `model` |

- The API key's workspace is `scope.workspace_id` (no top-level `workspace_id`).
- The messages usage endpoint is labelled "[Legacy]" in the docs; the shape above is current.

## GitHub (REST)

Docs: https://docs.github.com/en/rest/copilot/copilot-user-management,
https://docs.github.com/en/organizations/keeping-your-organization-secure/managing-security-settings-for-your-organization/audit-log-events-for-your-organization.

| File | Wrapper | Fields used |
|---|---|---|
| `org_members.json` | array | Simple User: `login`, `id`, `type`, `site_admin` |
| `member_emails.json` | array | Assumption: `{login, verified_domain_emails: [...]}` from the GraphQL field `User.organizationVerifiedDomainEmails` (not checked this session) |
| `copilot_seats.json` | `{"total_seats", "seats": [...]}` | `assignee{login, id}`, `created_at`, `pending_cancellation_date`, `last_activity_at`, `last_activity_editor`, `plan_type` (`business`/`enterprise`) |
| `audit_log.json` | array | `@timestamp` (integer ms), `action`, `actor`, `user`, `org`, `created_at` (integer ms) |

- Fine-grained token actions: `personal_access_token.request_created`,
  `personal_access_token.access_granted`; there is no `request_approved`. Member removal:
  `org.remove_member`.
- Pack v1 wrote `@timestamp` as an ISO string; the documentation says integer.

## Microsoft 365 Copilot

| File | Docs | Fields used |
|---|---|---|
| `seats.json` | Graph `licenseDetails` | Assumption: `{userId, userPrincipalName, licenseDetails: [{skuId, skuPartNumber}]}`; **Unconfirmed:** `skuPartNumber` value `Microsoft_365_Copilot` |
| `copilot_interactions.json` | https://learn.microsoft.com/en-us/office/office-365-management-api/copilot-schema | `CreationTime`, `Id`, `Operation` (`CopilotInteraction`), `RecordType` (261), `UserId`, `Workload` (`Copilot`), `CopilotEventData{AppHost, Contexts[]{Id, Type}, ThreadId, AccessedResources[]{Id, Name, SensitivityLabelId, Type, Action, SiteUrl}}` |

Metadata only: `Messages` sizes are not written, and no prompt or response text exists anywhere.

## Adapter assumptions

The mappings live in `src/soldado/adapters/<source>/mapping.yaml`. Beyond the fields above:

- **Assumption:** snapshot records with no time of their own (users, groups, service
  principals, project membership) are dated at the ingest `as_of`: the latest timestamp across
  all adapter events, or `as_of` in `sources.yaml`.
- **Assumption:** an `appRoleAssignment` without `appRoleValue` is named from a small built-in
  table of Graph `appRoleId`s (`Files.ReadWrite.All`, `Mail.ReadWrite`, `Files.Read.All`,
  `Sites.Read.All`); any other id is kept as `appRoleId:<id>`.
- **Optional (beta):** `authenticationRequirement` and `authenticationDetails` on sign-ins are
  kept when present.
- **Assumption:** Entra `directoryAudits` with activity `Disable account` mark the target user
  disabled at that time; GitHub `org.remove_member` marks the account `org_member: false`.
- Secrets are never read: Entra `passwordCredentials` keep `keyId`, dates and display name and
  drop `hint`; OpenAI keys keep `id` and the last four of `redacted_value`; Anthropic keys keep
  `id` and the last four of `partial_key_hint`.
- `source_system` and the event-id prefix are the adapter name (`m365_copilot`); `platform` is
  the vendor platform (`m365`).
- **Assumption (Anthropic):** an API key has no owner field; its creator (`created_by`, type
  `user`) is treated as its owner. A key created by another kind of principal has no owner.
- **Anthropic usage is in tokens.** The messages usage report has no request count, so contract
  v0.2 `ai_usage` needs `requests` *or* a token count (`tokens_in`, `tokens_out`). Tokens are
  `uncached_input_tokens` + `output_tokens`; `cache_read_input_tokens` is kept as an attribute
  and not counted.
- **Assumption (Anthropic):** `workspace_admin` is recorded as a workspace role, not as
  ownership of the workspace.
- **Assumption (Okta):** `DEPROVISIONED` and `SUSPENDED` users are disabled; any other status
  is enabled, from the earliest date given (`statusChanged`, or `published` of
  `user.lifecycle.deactivate` / `user.lifecycle.suspend` in the System Log). Other System Log
  events are ignored.
- **Okta apps** are kept as `app:okta:<id>` (`kind: sso_app`) and assignments as `member_of`;
  a `DEPROVISIONED` assignment is not drawn.
- **Microsoft 365 Copilot:** a seat is a `licenseDetails` entry whose `skuPartNumber` is
  `Microsoft_365_Copilot` (**Unconfirmed**, see above); other licences are skipped.
  `CopilotInteraction` records become `data_access` events, one per accessed resource, with the
  app host and thread id; no message content or sizes.
- The open estate keeps one account per platform. It does not join accounts into people: an
  account is the platform's own record (`account:<platform>:<id>`).
