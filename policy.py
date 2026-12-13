"""Pure policy for the Kanzo plugin. No Hermes or network imports."""

CAPS = ("read", "create", "comment", "update")


def parse_dispatch(entries):
    """['slug:model@provider'] -> {'slug': (model, provider)}.

    'default' (or an empty side) means: omit the flag and let the worker use
    the profile's current model/provider. Bad rows are skipped.
    """
    out = {}
    for row in entries or []:
        if not isinstance(row, str) or ":" not in row or "@" not in row:
            continue
        slug, _, rest = row.partition(":")
        model, _, provider = rest.partition("@")
        slug, model, provider = slug.strip(), model.strip(), provider.strip()
        if not slug or (not model and not provider):
            continue
        model = None if model.lower() in ("default", "") else model
        provider = None if provider.lower() in ("default", "") else provider
        out[slug] = (model, provider)
    return out


def parse_projects(entries):
    """['slug:read,create'] -> {'slug': {'read','create'}}. Bad rows are skipped."""
    out = {}
    for row in entries or []:
        if not isinstance(row, str) or ":" not in row:
            continue
        slug, _, raw = row.partition(":")
        slug = slug.strip()
        caps = {c.strip() for c in raw.split(",") if c.strip() in CAPS}
        if slug and caps:
            out[slug] = caps
    return out


def resolve_project(projects, requested, default=""):
    """Return the slug to use, or '' when it is not enabled."""
    slug = (requested or default or "").strip()
    return slug if slug in projects else ""


def allowed(projects, slug, cap):
    return bool(slug) and cap in projects.get(slug, set())


def visible_slugs(projects):
    return sorted(projects)
