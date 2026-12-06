"""Sign up / log in with Apple (owner, 2026-12-07). Same rules as Google (google_login.py, main.google_auth):
the app sends ONLY Apple's identity token; we check its signature against Apple's public keys, issuer https://appleid.apple.com and audience
= our app's bundle id (the iPhone app) or the web Services ID (APPLE_SERVICES_ID, only if a web button is ever added). Users are found by
users.apple_sub, NEVER by email. Apple may hand out a private relay address (…@privaterelay.appleid.com) or, rarely, no email at all: then the
login name is apple-<part of the sub>. App Store rule 4.8: an iPhone app that offers Google sign-in must also offer Sign in with Apple.
On by default (APPLE_SIGNIN=0 turns it off); the app shows the button only from iOS build 5 (needs the "Sign in with Apple" capability on the App ID co.bronicon.recat and a store build with it)."""
import os
import threading

from fastapi import HTTPException

ISSUER = "https://appleid.apple.com"
KEYS_URL = "https://appleid.apple.com/auth/keys"
BUNDLE_ID = os.getenv("APPLE_BUNDLE_ID", "co.bronicon.recat").strip()
SERVICES_ID = os.getenv("APPLE_SERVICES_ID", "").strip()
PER_IP = (int(os.getenv("APPLE_LOGIN_PER_IP", "20")), 900)

EMAIL_EXISTS = ("This email already has an account here. Log in with your username and password.")
BAD_TOKEN = "Apple sign-in did not work. Please try again."
OFF = "Apple sign-in is not available right now."

_jwks = None
_lock = threading.Lock()


def enabled() -> bool:
    return os.getenv("APPLE_SIGNIN", "1").strip().lower() in ("1", "true", "yes", "on") and bool(BUNDLE_ID)


def audiences() -> list[str]:
    return [a for a in (BUNDLE_ID, SERVICES_ID) if a]


def _keys():
    global _jwks
    with _lock:
        if _jwks is None:
            import jwt
            _jwks = jwt.PyJWKClient(KEYS_URL, cache_keys=True, lifespan=86400, timeout=10)
        return _jwks


def _verify(token: str) -> dict:
    """The checked token's claims. Tests replace this function."""
    import jwt
    key = _keys().get_signing_key_from_jwt(token).key
    return jwt.decode(token, key, algorithms=["RS256"], audience=audiences(), issuer=ISSUER, leeway=60)


def login_name(claims_sub: str, email: str | None) -> str:
    return (email or f"apple-{claims_sub.replace('.', '')[:16].lower()}")[:255]


def verify(token: str) -> dict:
    """Check an identity token -> {sub, email (may be '')}. 503 when off, 422 when the token is not good."""
    if not enabled():
        raise HTTPException(status_code=503, detail=OFF)
    if not token or len(token) > 4096:
        raise HTTPException(status_code=422, detail=BAD_TOKEN)
    try:
        claims = _verify(token)
    except Exception as e:   # wrong signature / audience / expired / malformed / keys not reachable
        print(f"[apple] token refused: {str(e)[:200]}", flush=True)
        raise HTTPException(status_code=422, detail=BAD_TOKEN)
    if claims.get("iss") != ISSUER or claims.get("aud") not in audiences() or not claims.get("sub"):
        raise HTTPException(status_code=422, detail=BAD_TOKEN)
    email = str(claims.get("email") or "").strip().lower()
    verified = claims.get("email_verified")
    if email and not (verified is True or str(verified).lower() == "true"):
        email = ""   # an unverified address is never used as a login name
    return {"sub": str(claims["sub"]), "email": email}
