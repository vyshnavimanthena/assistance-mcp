"""Which role may do what (R12). The only place permissions are decided."""

from .errors import FORBIDDEN, AppError
from .identity import Caller

CASE_WORKER = "CASE_WORKER"
PROGRAM_MANAGER = "PROGRAM_MANAGER"
FINANCE = "FINANCE"
ALL_ROLES = frozenset({CASE_WORKER, PROGRAM_MANAGER, FINANCE})

PERMISSIONS: dict[str, frozenset[str]] = {
    "read": ALL_ROLES,
    "create_request": frozenset({CASE_WORKER}),
    "approve_request": frozenset({PROGRAM_MANAGER}),
    "reject_request": frozenset({PROGRAM_MANAGER}),
    "record_payment": frozenset({FINANCE}),
}


def authorize(caller: Caller, action: str) -> None:
    allowed = PERMISSIONS[action]
    if caller.role not in allowed:
        raise AppError(FORBIDDEN, f"Role {caller.role} may not perform {action}.")
