"""Shared local and PR branch policy."""

from urllib.parse import urlsplit

REPOSITORY = "illusion-Thea/ProductFlow"
LONG_LIVED = frozenset({"main", "develop", "release"})
# Retired names stay reserved while existing clones and migration backups remain.
RETIRED = frozenset({"test", "production"})
PROTECTED = LONG_LIVED | RETIRED
PREFIXES = ("feat/", "fix/", "chore/", "docs/", "wip/")
EVENTS = ("pre-commit", "pre-merge-commit", "pre-applypatch", "pre-rebase", "pre-push", "reference-transaction")
CHECKS = ("Source policy", "Governance (ubuntu-latest)", "Governance (windows-latest)", "Backend", "Frontend")
WORKFLOW = ".github/workflows/governance-ci.yml"


class Refused(RuntimeError):
    """A request did not meet the documented governance contract."""


def task_branch(name: str) -> bool:
    return name.startswith(PREFIXES) and name.split("/", 1)[1] != ""


def protected_ref(ref: str) -> bool:
    return ref.startswith("refs/heads/") and ref[11:].casefold() in PROTECTED


def require_task(name: str) -> None:
    if not task_branch(name):
        raise Refused(f"Task branch required, got {name or 'detached HEAD'!r}; protected branches remain frozen")


def allowed_remote(value: str) -> bool:
    try:
        if value.startswith("git@github.com:"):
            path = value.removeprefix("git@github.com:")
        else:
            url = urlsplit(value)
            if url.scheme not in {"https", "ssh"} or url.hostname != "github.com":
                return False
            if url.port not in {None, 443 if url.scheme == "https" else 22}:
                return False
            if url.password or url.query or url.fragment:
                return False
            if (url.scheme == "https" and url.username) or (url.scheme == "ssh" and url.username != "git"):
                return False
            path = url.path.lstrip("/")
        return path.rstrip("/").removesuffix(".git").casefold() == REPOSITORY.casefold()
    except ValueError:
        return False


def check_source(pr: dict) -> None:
    """Validate API pull-request objects, never caller-provided display labels."""
    try:
        head, base = pr["head"], pr["base"]
        if any(side["repo"]["full_name"].casefold() != REPOSITORY.casefold() for side in (head, base)):
            raise Refused("Both PR repositories must be the owned repository")
        source, target = head["ref"], base["ref"]
    except (KeyError, TypeError, AttributeError) as exc:
        raise Refused("Incomplete PR source identity") from exc
    allowed = (target == "develop" and task_branch(source)) or (source, target) in {
        ("develop", "release"), ("release", "main")
    }
    if not allowed:
        raise Refused(f"Invalid promotion source: {source} -> {target}")
