from typing import Literal


class RetrievalError(Exception):
    def __init__(self, code: str, status: Literal["failed", "blocked", "unsupported"] = "failed"):
        self.code = code
        self.status = status
        super().__init__(code)
