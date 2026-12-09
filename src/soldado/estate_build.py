"""Build the asserted estate graph from contract v0.2 facts.

1. Snapshots become nodes: accounts, groups, roles, apps, AI projects, service accounts,
   credentials, seats.
2. Asserted links from the sources: a personal key -> its owner; a service-account key ->
   its project -> the project owners; a seat -> its user; an app -> its owners and grants.
   Memberships, roles, PIM eligibility and Conditional Access exclusions too.
3. Observed activity: sign-ins, model usage per credential.

The build is a list of named steps. Plug-ins insert their own (`Registry.add_estate_step`)
before or after the step they name. Edges from an account are drawn from `who(account)`:
the account itself unless a step has set `account_person`, so each platform shows its own
accounts.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any

from soldado.config import Config
from soldado.contract import parse_ts, tables
from soldado.estate import Estate

# Service principals that front an AI platform: a sign-in to one of these is a model call.
AI_RESOURCES = {"microsoft cognitive services": "azure-openai/cognitive-services",
                "azure openai": "azure-openai/service", "azure ai services":
                "azure-openai/ai-services"}

StepFn = Callable[["EstateBuilder"], None]


def ref(prefix: str, platform: str, value: Any) -> str:
    """A node key from a source id; a value that already is a key of that type is kept."""
    text = str(value)
    return text if text.startswith(prefix + ":") else f"{prefix}:{platform}:{text}"


def platform_of(event: dict[str, Any]) -> str:
    return str(event.get("platform") or event.get("source_system") or "unknown")


def estate_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The v0.2 facts in a build's input: everything that is not an AI-session event."""
    estate_types = tables().estate_types
    return [e for e in events
            if e.get("type") in estate_types
            or (e.get("type") == "signin" and not e.get("session"))]


class NoResolver:
    """Accounts are not resolved to persons: each account stands for itself."""

    def person_for_email(self, value: Any) -> str | None:
        return None

    def late_resolve(self, builder: EstateBuilder, account: str, emails: list[Any]) -> None:
        return None


# The open steps, in order. Plug-in steps go in after the step they name.
BASE_STEPS: tuple[tuple[str, StepFn], ...] = (
    ("snapshots", lambda b: b.snapshots(b.by_type["entity_snapshot"])),
    ("memberships", lambda b: b.memberships(b.by_type["membership"])),
    ("ownerships", lambda b: b.ownerships(b.by_type["ownership"])),
    ("credentials", lambda b: b.credentials()),
    ("grants", lambda b: b.grants(b.by_type["grant"])),
    ("policies", lambda b: b.policies(b.by_type["policy_snapshot"])),
    ("signins", lambda b: b.signins(b.by_type["signin"])),
    ("usage", lambda b: b.usage(b.by_type["ai_usage"])),
    ("seats", lambda b: b.seats()),
)


def compose(extra: Iterable[Any]) -> list[tuple[str, StepFn]]:
    """The open steps with each extra step (`.name`, `.fn`, `.after`, `.before`) inserted
    right after the step named by `after`, or right before the one named by `before`, in the
    order given; a step naming no known step goes at the end."""
    steps = list(BASE_STEPS)
    for step in extra:
        names = [name for name, _ in steps]
        before = getattr(step, "before", None)
        if before in names:
            at = names.index(before)
        elif step.after in names:
            at = names.index(step.after) + 1
        else:
            at = len(steps)
        steps.insert(at, (step.name, step.fn))
    return steps


class EstateBuilder:
    def __init__(self, config: Config, context: Any = None, steps: Iterable[Any] | None = None,
                 extras: dict[str, Any] | None = None) -> None:
        """`context`: the engine's `BuildContext` (graph, sessions), for steps that need the
        activity graph. `steps`: extra steps; None takes the plug-ins' (registry)."""
        if steps is None:
            from soldado.plugins import active

            steps = active().estate_steps
        self.config = config
        self.context = context
        if extras is None:
            extras = getattr(context, "extras", None)
        self.extras: dict[str, Any] = extras if extras is not None else {}
        self.steps = compose(steps)
        self.resolver: Any = NoResolver()
        self.est = Estate()
        self.by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.account_person: dict[str, str] = {}  # account key -> person key
        self.sp_app: dict[str, str] = {}  # service principal id -> app key
        self.role_keys: dict[str, str] = {}  # role id or template id -> role key

    # helpers --------------------------------------------------------------------
    def who(self, account: str) -> str:
        """The person an account resolves to, else the account itself."""
        return self.account_person.get(account, account)

    def entra_principal(self, principal_id: str) -> str:
        """An Entra object id: a user account (-> person) or a service principal (-> app)."""
        if ":" in principal_id:  # already a node key
            return self.who(principal_id)
        if principal_id in self.sp_app:
            return self.sp_app[principal_id]
        key = f"account:entra:{principal_id}"
        if not self.est.has(key):
            # Referenced but not in the users export.
            self.est.node(key, platform="entra", missing=True)
        return self.who(key)

    # build ----------------------------------------------------------------------
    def build(self, events: list[dict[str, Any]]) -> Estate:
        facts = estate_events(events)
        for event in facts:
            self.by_type[event["type"]].append(event)
        times = [t for t in (parse_ts(e.get("ts")) for e in facts) if t]
        self.est.as_of = max(times).strftime("%Y-%m-%dT%H:%M:%SZ") if times else None
        for _, step in self.steps:
            step(self)
        return self.est

    # 1. snapshots ---------------------------------------------------------------
    def snapshots(self, events: list[dict[str, Any]]) -> None:
        # Service principals first, so owners and grants that name one find its app.
        order = {"application": 0, "service_principal": 1}
        for event in sorted(events, key=lambda e: order.get(e["entity_type"], 2)):
            platform, etype, eid = platform_of(event), event["entity_type"], event["entity_id"]
            attrs = dict(event.get("attrs") or {})
            src = {"platform": platform}
            if etype == "account":
                key = f"account:{platform}:{eid}"
                if attrs.get("change") == "disabled":
                    self.est.node(key, **src, enabled=False,
                                  disabled_at=attrs.get("disabled_at"),
                                  disabled_event=event["event_id"])
                    continue
                self.est.node(key, **src, **{k: v for k, v in attrs.items()},
                              event_id=event["event_id"])
            elif etype == "group":
                self.est.node(f"group:{platform}:{eid}", **src, name=attrs.get("display_name"))
            elif etype == "role":
                key = f"role:{platform}:{attrs.get('display_name') or eid}"
                self.est.node(key, **src, name=attrs.get("display_name"), role_id=eid,
                              template_id=attrs.get("template_id"))
                self.role_keys[eid] = key
                if attrs.get("template_id"):
                    self.role_keys[attrs["template_id"]] = key
            elif etype == "application":
                self.est.node(f"app:{platform}:{eid}", **src, name=attrs.get("display_name"),
                              kind=attrs.get("kind") or "application",
                              object_id=attrs.get("object_id"),
                              created_at=attrs.get("created_at"), tags=attrs.get("tags"),
                              credentials=attrs.get("credentials"))
            elif etype == "service_principal":
                app_id = attrs.get("app_id") or eid
                key = f"app:{platform}:{app_id}"
                known = self.est.get(key, "kind") == "application"
                self.est.node(key, **src, name=attrs.get("display_name"), sp_id=eid,
                              sp_type=attrs.get("sp_type"), owner_org=attrs.get("owner_org"))
                if not known:
                    kind = ("managed_identity" if attrs.get("sp_type") == "ManagedIdentity"
                            else "service_principal")
                    self.est.node(key, kind=kind)
                self.sp_app[eid] = key
            elif etype == "ai_project":
                self.est.node(f"aiproject:{platform}:{eid}", **src,
                              name=attrs.get("display_name"), status=attrs.get("status"))
            elif etype == "service_account":
                key = f"svcacct:{platform}:{eid}"
                self.est.node(key, **src, name=attrs.get("display_name"),
                              created_at=event.get("ts"), project_id=attrs.get("project_id"))
                if attrs.get("project_id"):
                    self.est.link(key, "belongs_to_project",
                                  f"aiproject:{platform}:{attrs['project_id']}", "asserted",
                                  platform, event_id=event["event_id"])
            elif etype == "credential":
                key = f"cred:{platform}:{eid}"
                self.est.node(key, **src, name=attrs.get("display_name"),
                              last4=attrs.get("last4"), status=attrs.get("status", "active"),
                              kind=attrs.get("kind"), created_at=attrs.get("created_at")
                              or event.get("ts"), last_used_at=attrs.get("last_used_at"),
                              project_id=attrs.get("project_id"),
                              owner_type=attrs.get("owner_type"),
                              owner_email=attrs.get("owner_email"),
                              owner_account=(f"account:{platform}:{attrs['owner_user_id']}"
                                             if attrs.get("owner_user_id") else None),
                              owner_service_account=attrs.get("owner_service_account"),
                              event_id=event["event_id"])
                if attrs.get("project_id"):
                    self.est.link(key, "belongs_to_project",
                                  f"aiproject:{platform}:{attrs['project_id']}", "asserted",
                                  platform, event_id=event["event_id"])
            elif etype == "seat":
                self.est.node(f"seat:{platform}:{eid}", **src, **attrs,
                              event_id=event["event_id"])
            elif etype == "resource":
                key = self.resource(attrs.get("resource_type") or "file",
                                    attrs.get("display_name") or eid, attrs.get("url"),
                                    event["event_id"])
                self.est.node(key, drive_item_id=attrs.get("drive_item_id"))
        # Own apps vs third-party: an app with an application object is ours, and so is any
        # service principal published by the same organisation, and any managed identity.
        own_orgs = {self.est.get(k, "owner_org") for k in self.est.nodes("application")
                    if self.est.get(k, "kind") == "application"} - {None}
        for key in self.est.nodes("application"):
            kind = self.est.get(key, "kind")
            external = kind == "service_principal" and \
                self.est.get(key, "owner_org") not in own_orgs
            self.est.node(key, external=external)

    # 2. structure and ownership -------------------------------------------------
    def memberships(self, events: list[dict[str, Any]]) -> None:
        for e in events:
            platform, rel = platform_of(e), e["relation"]
            if platform == "entra":
                member = self.entra_principal(e["member"])
                if rel == "member":
                    self.est.link(member, "member_of", ref("group", "entra", e["container"]),
                                  "asserted", "entra", event_id=e["event_id"])
                elif rel in ("role", "eligible"):
                    role = self.role_keys.get(e["container"], ref("role", "entra", e["container"]))
                    self.est.link(member, "has_role" if rel == "role" else "eligible_for",
                                  role, "asserted", "entra", event_id=e["event_id"],
                                  scope=(e.get("attrs") or {}).get("scope"))
            elif platform == "okta" and rel == "member":
                attrs = e.get("attrs") or {}
                if attrs.get("status") == "DEPROVISIONED":
                    continue  # the assignment is already removed
                self.est.link(self.who(ref("account", "okta", e["member"])), "member_of",
                              ref("app", "okta", e["container"]), "asserted", "okta",
                              event_id=e["event_id"], scope=attrs.get("scope"))
            elif rel in ("project_member", "workspace_member"):
                account = ref("account", platform, e["member"])
                project = ref("aiproject", platform, e["container"])
                attrs = e.get("attrs") or {}
                if not self.est.has(account):
                    self.est.node(account, platform=platform, email=attrs.get("email"))
                    self._late_resolve(account, [attrs.get("email")])
                person = self.who(account)
                self.est.link(person, "member_of", project, "asserted", platform,
                              event_id=e["event_id"], role=attrs.get("role"))
                if attrs.get("role") == "owner":
                    self.est.link(person, "owns", project, "asserted", platform,
                                  event_id=e["event_id"])

    def _late_resolve(self, account: str, emails: list[Any]) -> None:
        self.resolver.late_resolve(self, account, emails)

    def ownerships(self, events: list[dict[str, Any]]) -> None:
        for e in events:
            platform, attrs = platform_of(e), e.get("attrs") or {}
            if platform == "entra":
                app = ref("app", "entra", e["subject"])
                self.est.node(app)
                owner = self.entra_principal(e["owner"])
                self.est.link(owner, "owns", app, "asserted", "entra", event_id=e["event_id"],
                              on_service_principal=attrs.get("on_service_principal") or None)
                continue
            subject_type = attrs.get("subject_type")
            prefix = {"credential": "cred", "service_account": "svcacct",
                      "ai_project": "aiproject"}.get(subject_type)
            if prefix is None:
                prefix = str(e["subject"]).split(":", 1)[0] if ":" in str(e["subject"]) \
                    else None
            if prefix is None:
                continue
            subject = ref(prefix, platform, e["subject"])
            self.est.node(subject, platform=platform)
            account = ref("account", platform, e["owner"])
            if not self.est.has(account):
                self.est.node(account, platform=platform, email=attrs.get("owner_email"))
                self._late_resolve(account, [attrs.get("owner_email")])
            if e["relation"] == "creator":
                self.est.link(subject, "created_by", self.who(account), "asserted", platform,
                              event_id=e["event_id"])
            elif e["relation"] == "owner":
                self.est.link(self.who(account), "owns", subject, "asserted", platform,
                              event_id=e["event_id"])

    def credentials(self) -> None:
        """A personal key -> its user; a service-account key -> its service account."""
        for cred in self.est.nodes("credential"):
            a = self.est.attrs(cred)
            platform = a.get("platform")
            if a.get("owner_type") == "user":
                account = a.get("owner_account")
                if account and not self.est.has(account):
                    self.est.node(account, platform=platform, email=a.get("owner_email"))
                    self._late_resolve(account, [a.get("owner_email")])
                owner = self.who(account) if account else None
                if owner is None and a.get("owner_email"):
                    owner = self.resolver.person_for_email(a["owner_email"])
                if owner:
                    self.est.link(owner, "owns", cred, "asserted", platform,
                                  event_id=a.get("event_id"))
                    self.est.node(cred, personal=True)
            elif a.get("owner_type") == "service_account" and a.get("owner_service_account"):
                svc = f"svcacct:{platform}:{a['owner_service_account']}"
                self.est.link(svc, "has_credential", cred, "asserted", platform,
                              event_id=a.get("event_id"))
                self.est.node(cred, personal=False)

    def grants(self, events: list[dict[str, Any]]) -> None:
        for e in events:
            platform, attrs = platform_of(e), e.get("attrs") or {}
            if platform == "github":
                account = f"account:github:{e['grantee']}"
                if not self.est.has(account):
                    self.est.node(account, platform="github")
                token = f"cred:github:pat-{e['grantee']}-{e['ts'][:10]}"
                state = attrs.get("state", "granted")
                self.est.node(token, platform="github", kind=attrs.get("kind", "token"),
                              status="active" if state == "granted" else "revoked",
                              created_at=e["ts"], approved_by=attrs.get("approved_by"),
                              personal=True, event_id=e["event_id"])
                self.est.link(self.who(account), "owns", token, "asserted", "github",
                              event_id=e["event_id"])
                continue
            grantee = self.sp_app.get(e["grantee"], ref("app", platform, e["grantee"]))
            resource_sp = attrs.get("resource")
            resource_app = self.sp_app.get(resource_sp or "")
            resource_name = (self.est.get(resource_app, "name") if resource_app
                             else attrs.get("resource_name")) or resource_sp or "unknown"
            resource = (f"resource:api:{resource_app.split(':', 2)[2]}" if resource_app
                        else f"resource:api:{resource_sp or 'unknown'}")
            self.est.node(resource, name=resource_name)
            consent = attrs.get("consent_type")
            self.est.link(grantee, "granted", resource, "asserted", platform,
                          event_id=e["event_id"], grant_type=e["grant_type"],
                          scopes=list(e.get("scopes") or []), consent_type=consent)
            if e.get("consented_by"):
                person = self.entra_principal(e["consented_by"])
                self.est.link(grantee, "consented_by", person, "asserted", platform,
                              event_id=e["event_id"], scopes=list(e.get("scopes") or []),
                              consent_type=consent)

    def policies(self, events: list[dict[str, Any]]) -> None:
        for e in events:
            key = f"policy:{platform_of(e)}:{e['policy_id']}"
            attrs = e.get("attrs") or {}
            self.est.node(key, name=attrs.get("display_name"), state=e["state"],
                          controls=list(e.get("controls") or []),
                          include=e.get("include") or {}, exclude=e.get("exclude") or {},
                          event_id=e["event_id"], kind="conditional_access")
            exclude = e.get("exclude") or {}
            for uid in exclude.get("users") or []:
                self.est.link(self.entra_principal(uid), "excluded_from", key, "asserted",
                              platform_of(e), event_id=e["event_id"])
            for gid in exclude.get("groups") or []:
                self.est.link(f"group:entra:{gid}", "excluded_from", key, "asserted",
                              platform_of(e), event_id=e["event_id"])

    # 3. activity ----------------------------------------------------------------
    def signins(self, events: list[dict[str, Any]]) -> None:
        for e in events:
            attrs = e.get("attrs") or {}
            app = self.est.node(ref("app", platform_of(e), e["client_app_id"])) \
                if e.get("client_app_id") else None
            detail = {"ca_result": e.get("ca_result"), "mfa_method": e.get("mfa_method"),
                      "risk_level": e.get("risk_level"),
                      "auth_methods": attrs.get("auth_methods"), "ts": e["ts"],
                      "country": attrs.get("country")}
            if attrs.get("principal_type") == "service_principal":
                app = self.sp_app.get(e["actor"], app)
                if app is None:
                    continue
                if e.get("risk_level") in ("medium", "high"):
                    risky = list(self.est.get(app, "risky_signins") or [])
                    risky.append({"ts": e["ts"], "risk_level": e["risk_level"],
                                  "country": attrs.get("country"), "event_id": e["event_id"]})
                    self.est.node(app, risky_signins=risky)
                resource = str(attrs.get("resource_name") or "").lower()
                if resource in AI_RESOURCES:
                    self.est.link(app, "calls_model", f"model:{AI_RESOURCES[resource]}",
                                  "observed", platform_of(e), event_id=e["event_id"],
                                  valid_from=e["ts"], via="managed identity sign-in"
                                  if "managedIdentity" in (attrs.get("sign_in_types") or [])
                                  else "service principal sign-in")
                continue
            account = None
            person = self.resolver.person_for_email(e["actor"])
            if person is None and attrs.get("user_id"):
                account = f"account:entra:{attrs['user_id']}"
                person = self.account_person.get(account)
            who = person or account or f"account:unknown:{e['actor']}"
            if app:
                self.est.link(who, "accessed", app, "observed", platform_of(e),
                              event_id=e["event_id"], valid_from=e["ts"], activity="signin",
                              **detail)

    def usage(self, events: list[dict[str, Any]]) -> None:
        per: dict[tuple[str, str], dict[str, Any]] = {}
        for e in sorted(events, key=lambda x: x["ts"]):
            cred = ref("cred", platform_of(e), e["credential"])
            if not self.est.has(cred):
                self.est.node(cred, platform=platform_of(e), unknown_key=True)
                self.est.data_issues.append({"issue": "usage for a credential not in the key "
                                      "inventory", "node": cred, "event_id": e["event_id"]})
            bucket = (e.get("attrs") or {}).get("bucket", "1d")
            tokens = int(e.get("tokens_in") or 0) + int(e.get("tokens_out") or 0)
            # A source that counts requests is measured in requests; one that counts only
            # tokens (Anthropic) is measured in tokens. One credential has one unit.
            unit = "requests" if e.get("requests") is not None else "tokens"
            amount = int(e.get("requests") or 0) if unit == "requests" else tokens
            a = self.est.attrs(cred)
            daily = dict(a.get("usage_daily") or {})
            hourly = dict(a.get("usage_hourly") or {})
            if bucket == "1h":
                hourly[e["ts"]] = hourly.get(e["ts"], 0) + amount
            else:
                daily[e["ts"][:10]] = daily.get(e["ts"][:10], 0) + amount
            first = min(filter(None, [a.get("first_used"), e["ts"]]))
            last = max(filter(None, [a.get("last_used"), e["ts"]]))
            self.est.node(cred, usage_daily=daily, usage_hourly=hourly, first_used=first,
                          last_used=last, usage_unit=a.get("usage_unit") or unit,
                          usage_total=int(a.get("usage_total") or 0)
                          + (amount if bucket != "1h" else 0))
            requests = int(e.get("requests") or 0)
            model = f"model:{platform_of(e)}/{e['model']}"
            item = per.setdefault((cred, model), {"requests": 0, "tokens_in": 0,
                                                  "tokens_out": 0, "first": e["ts"],
                                                  "last": e["ts"], "event_ids": []})
            if bucket != "1h":
                item["requests"] += requests
                item["tokens_in"] += int(e.get("tokens_in") or 0)
                item["tokens_out"] += int(e.get("tokens_out") or 0)
            item["last"] = e["ts"]
            item["event_ids"].append(e["event_id"])
        for (cred, model), item in sorted(per.items()):
            self.est.link(cred, "calls_model", model, "observed",
                          self.est.get(cred, "platform") or "unknown",
                          event_id=item["event_ids"][0], valid_from=item["first"],
                          valid_to=item["last"], requests=item["requests"],
                          tokens_in=item["tokens_in"], tokens_out=item["tokens_out"],
                          buckets=len(item["event_ids"]))

    def seats(self) -> None:
        for seat in self.est.nodes("seat"):
            a = self.est.attrs(seat)
            platform = a.get("platform")
            account = f"account:{platform}:{a.get('assignee')}"
            if not self.est.has(account):
                email = a.get("assignee") if "@" in str(a.get("assignee")) else None
                self.est.node(account, platform=platform, email=email)
                if email:
                    self._late_resolve(account, [email])
            self.est.link(self.who(account), "assigned_seat", seat, "asserted", platform,
                          event_id=a.get("event_id"))

    def resource(self, rtype: str, name: Any, location: Any = None,
                 event_id: str | None = None) -> str:
        """`resource:file:<name>`: files are keyed by their lowercased name, the key the v0.1
        interaction logs use (Assumption: one name, one file; every path seen is kept)."""
        rtype = str(rtype or "file").lower()
        text = str(name or location or "unknown")
        if rtype == "site":
            text = text.split("://", 1)[-1].rstrip("/")
        elif "/" in text:
            text = text.rstrip("/").rsplit("/", 1)[-1]
        key = f"resource:{rtype}:{text.lower()}"
        self.est.node(key, name=str(name or text), resource_type=rtype)
        if location:
            places = list(self.est.get(key, "locations") or [])
            if str(location) not in places:
                places.append(str(location))
            self.est.node(key, locations=places)
        if event_id and not self.est.get(key, "event_id"):
            self.est.node(key, event_id=event_id)
        return key
