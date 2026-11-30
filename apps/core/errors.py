"""A business rule refused the action. Raised anywhere below a web request (services, models, signals): the request's
transaction is rolled back as a whole and the person sees the message."""
from contextvars import ContextVar

# True while a person's write request is running; data repair commands (ledger_sync, restore, seeding) are not limited
enforcing = ContextVar('business_rules_enforced', default=False)


class BusinessError(Exception):
    pass
