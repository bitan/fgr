"""Authentication and authorisation.

Dev mode accepts an X-Person-Id header so the API can be exercised without an
identity provider. Anything else requires a signed bearer token: HS256 in dev,
and the campus OIDC issuer's RS256 key in production (swap the verifier, keep
the dependency signature, and every route inherits MFA and short token life
from the IdP).
"""

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status

from ..config import settings


@dataclass(frozen=True)
class Principal:
    person_id: str
    roles: tuple[str, ...]

    def has_role(self, *wanted: str) -> bool:
        return bool(set(self.roles) & set(wanted))


def _decode_jwt(token: str) -> dict:
    try:
        import jwt  # PyJWT
    except ImportError as exc:  # pragma: no cover - dev without PyJWT
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            "PyJWT is not installed") from exc
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_alg],
                          options={"require": ["exp", "sub"]})
    except Exception as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from exc


def current_principal(
    authorization: str | None = Header(default=None),
    x_person_id: str | None = Header(default=None),
    x_roles: str | None = Header(default=None),
) -> Principal:
    if authorization and authorization.lower().startswith("bearer "):
        claims = _decode_jwt(authorization.split(" ", 1)[1])
        return Principal(person_id=claims["sub"], roles=tuple(claims.get("roles", [])))

    if settings.app_env == "dev" and x_person_id:
        roles = tuple(r.strip() for r in (x_roles or "student").split(",") if r.strip())
        return Principal(person_id=x_person_id, roles=roles)

    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")


def require_roles(*roles: str):
    def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if not principal.has_role(*roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient role")
        return principal
    return dependency
