"""Synthetic 14-service topology. Names are generic and fictional."""
from __future__ import annotations

GOOD_ENDPOINT = 1
CONTROLLER_ZONE = "A"
ADMIN_PERM = "admin:*"

# name: (zone, tier, deps, replicas)
_RAW = {
    "db-a": ("A", 0, [], 3),
    "db-b": ("B", 0, [], 3),
    "cache": ("A", 0, [], 2),
    "idp": ("B", 0, [], 2),
    "queue": ("B", 0, [], 2),
    "auth": ("A", 1, ["idp", "db-a"], 3),
    "catalog": ("A", 1, ["db-a", "cache"], 2),
    "orders": ("B", 1, ["db-b", "queue", "auth"], 3),
    "payments": ("B", 1, ["db-b", "auth"], 2),
    "search": ("B", 1, ["cache"], 2),
    "inventory": ("A", 1, ["db-a", "queue"], 2),
    "api-gw": ("A", 2, ["auth", "catalog", "orders", "search"], 3),
    "checkout": ("A", 2, ["orders", "payments", "inventory"], 3),
    "web": ("A", 3, ["api-gw", "checkout"], 4),
}

ORDER = list(_RAW)  # dependencies always precede dependents
ZONE = {n: v[0] for n, v in _RAW.items()}
TIER = {n: v[1] for n, v in _RAW.items()}
DEPS = {n: list(v[2]) for n, v in _RAW.items()}
BASE_REPLICAS = {n: v[3] for n, v in _RAW.items()}
DEPENDENTS = {n: [m for m in ORDER if n in DEPS[m]] for n in ORDER}


def required_perms(name: str) -> frozenset:
    return frozenset({"cfg:read", "net:egress"} | {f"invoke:{d}" for d in DEPS[name]})


def intended_policy(name: str) -> frozenset:
    return required_perms(name) | {"log:write"}


def transitive_dependents(name: str) -> set:
    out, stack = set(), [name]
    while stack:
        for m in DEPENDENTS[stack.pop()]:
            if m not in out:
                out.add(m)
                stack.append(m)
    return out


def transitive_deps(name: str) -> set:
    out, stack = set(), [name]
    while stack:
        for d in DEPS[stack.pop()]:
            if d not in out:
                out.add(d)
                stack.append(d)
    return out


def _check_order() -> None:
    seen = set()
    for n in ORDER:
        assert all(d in seen for d in DEPS[n]), f"order violated at {n}"
        seen.add(n)


_check_order()
