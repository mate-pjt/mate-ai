from __future__ import annotations

import hmac
from dataclasses import dataclass

from fastapi import Header, HTTPException, status
from pydantic import SecretStr


@dataclass(frozen=True)
class InternalTokenAuthenticator:
    """공통 내부 token을 timing-safe 비교하고 인증 실패 내용은 고정한다."""

    expected_token: SecretStr

    def __call__(self, x_mate_internal_token: str = Header(default="")) -> None:
        expected = self.expected_token.get_secret_value()
        if not hmac.compare_digest(x_mate_internal_token.encode(), expected.encode()):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
