class DomainError(Exception):
    def __init__(self, status: int, code: str, audit: dict | None = None):
        self.status = status
        self.code = code
        self.audit = audit
        super().__init__(code)
