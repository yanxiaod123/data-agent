from data_agent.errors import DomainError

ACTIVE = {"queued", "running", "waiting_approval", "cancelling"}
TERMINAL = {"succeeded", "failed", "cancelled", "expired"}
TRANSITIONS = {
    "queued": {"running", "cancelled", "expired", "failed"},
    "running": {
        "waiting_approval",
        "succeeded",
        "failed",
        "cancelling",
        "queued",
        "expired",
    },
    "waiting_approval": {"queued", "cancelled", "expired", "failed"},
    "cancelling": {"cancelled", "expired"},
}


def transition(run, target):
    if target not in TRANSITIONS.get(run.status, set()):
        raise DomainError(409, "INVALID_TRANSITION")
    run.status = target
