"""Sources, resources and destinations: URLs reduced to hosts, paths and addresses kept.

A URL is never kept whole: `mask_url` masks query and fragment values (and any password)
before a URL is stored on a node or an edge, since tokens often travel there."""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

from soldado.canonicals import CanonicalRef, ResolveContext, register
from soldado.config import Config

RESOURCE_TYPES = ("file", "site", "db", "generic")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def is_url(value: str) -> bool:
    return bool(re.match(r"^[a-z][a-z0-9+.-]*://", value.strip(), re.IGNORECASE))


def host_of(url: str) -> str:
    host = (urlsplit(url.strip()).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


MASK = "****"
KEEP_LAST = 4
# Values this short are masked whole: their last four characters would give most of them away.
SHORT_VALUE = 8


def mask_value(value: str) -> str:
    """`a1b2c3d4e5f6` -> `****e5f6`; a value of 8 characters or fewer -> `****`."""
    if not value:
        return value
    return MASK + value[-KEEP_LAST:] if len(value) > SHORT_VALUE else MASK


def _mask_pairs(text: str) -> str:
    out = []
    for pair in text.split("&"):
        key, sep, value = pair.partition("=")
        out.append(f"{key}{sep}{mask_value(value)}" if sep else pair)
    return "&".join(out)


def mask_url(url: str) -> str:
    """Keep scheme, host, path and every key name; mask query values, `key=value` fragment
    values and a password in the user part. Unparseable URLs lose query and fragment."""
    if not any(c in url for c in "?#@"):
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        return re.split(r"[?#]", url, maxsplit=1)[0]
    netloc = parts.netloc
    if "@" in netloc:
        user, host = netloc.rsplit("@", 1)
        name, sep, _password = user.partition(":")
        netloc = f"{name}{sep}{MASK if sep else ''}@{host}"
    fragment = _mask_pairs(parts.fragment) if "=" in parts.fragment else parts.fragment
    return urlunsplit((parts.scheme, netloc, parts.path, _mask_pairs(parts.query), fragment))


@register("source")
class SourceResolver:
    """Where content originally came from. URL -> host (full URL kept as `url`)."""

    entity_type = "source"

    def __init__(self, config: Config) -> None:
        self.config = config

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        value = str(raw_value).strip()
        if is_url(value) and host_of(value):
            return CanonicalRef(
                f"source:{host_of(value)}", "source",
                {"url": mask_url(value), "host": host_of(value)}, 1.0, "url_host",
            )
        return CanonicalRef(f"source:{value.lower()}", "source", {"host": None}, 1.0, "as_is")


@register("resource")
class ResourceResolver:
    """`site:finance` -> resource:site:finance; `payroll_q3.xlsx` -> resource:file:...

    The `field` hint (target, path, file, site, table, resource, attachment) picks the type
    when the value carries none.
    """

    entity_type = "resource"
    FIELD_TYPES = {"path": "file", "file": "file", "attachment": "file",
                   "site": "site", "table": "db"}

    def __init__(self, config: Config) -> None:
        self.config = config

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        value = str(raw_value).strip()
        if is_url(value):
            value = mask_url(value)
        prefix, sep, rest = value.partition(":")
        if sep and prefix.lower() in RESOURCE_TYPES and rest and not is_url(value):
            rtype, rid = prefix.lower(), rest
        else:
            rtype = self.FIELD_TYPES.get(context.hints.get("field", ""), "")
            if not rtype:
                rtype = "file" if re.search(r"[/\\]|\.[A-Za-z0-9]{1,5}$", value) else "generic"
            rid = value
        rid = rid.strip().lower()
        return CanonicalRef(f"resource:{rtype}:{rid}", "resource", {"rtype": rtype}, 1.0, "typed")


@register("destination")
class DestinationResolver:
    """Where data was sent: email -> dest:email:<addr>, URL -> dest:url:<host>."""

    entity_type = "destination"

    def __init__(self, config: Config) -> None:
        self.config = config

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        value = str(raw_value).strip()
        if EMAIL.match(value):
            address = value.lower()
            domain = address.split("@", 1)[1]
            return CanonicalRef(
                f"dest:email:{address}", "destination",
                {"dtype": "email", "host": domain}, 1.0, "email_normalised",
            )
        if is_url(value) and host_of(value):
            return CanonicalRef(
                f"dest:url:{host_of(value)}", "destination",
                {"dtype": "url", "host": host_of(value), "url": mask_url(value)}, 1.0,
                "url_host",
            )
        return CanonicalRef(
            f"dest:generic:{value.lower()}", "destination",
            {"dtype": "generic", "host": None}, 0.5, "unresolved",
        )
