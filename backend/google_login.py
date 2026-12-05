"""Sign up / log in with Google (owner, 2026-12-05). Ported from the owner's Laravel app to our FastAPI backend.

Flow: the page gets a Google ID token (web: Google Identity Services button; phone app: a native plugin, not built yet) and sends ONLY the
token to POST /api/auth/google. We check the token with Google's public keys (google-auth, already installed with google-genai) and never
trust anything the page says about the user. Rules (same as the other app):
  1. The token's audience must be one of OUR client IDs (GOOGLE_CLIENT_ID = the Web client, GOOGLE_EXTRA_CLIENT_IDS = iOS / Android clients).
  2. email_verified must be true (else 422).
  3. Users are found by users.google_sub (Google's user id), never by email.
  4. Never linked by email automatically: if the Google email is already a login name here, 409 "log in with your password and connect
     Google from Profile" (blocks account takeover).
  5. A new user = a normal Free account (same as "Create account": FREE_SIGNUP, referral code optional), login name = the Google email,
     a random password nobody knows (users.password_login = False).
  6. Suspended / banned / deactivated accounts and ended trial logins are refused (403), as in the password login.
  7. Disconnecting Google is refused when it is the only way to log in (no password of the user's own: ask the admin to set one).
Off until GOOGLE_CLIENT_ID is set (the login page hides the button: /api/auth/options google_client_id)."""
import os
import secrets
import threading

from fastapi import HTTPException

WEB_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
EXTRA_CLIENT_IDS = [c.strip() for c in os.getenv("GOOGLE_EXTRA_CLIENT_IDS", "").split(",") if c.strip()]
IOS_CLIENT_ID = os.getenv("GOOGLE_IOS_CLIENT_ID", "").strip()   # the phone app on iPhone signs in with the iOS client (its tokens carry it)
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
PER_IP = (int(os.getenv("GOOGLE_LOGIN_PER_IP", "20")), 900)   # Google logins per address per 15 minutes

EMAIL_EXISTS = ("This email already has an account here. Log in with your username and password, then connect Google from Profile.")
NOT_VERIFIED = "Your Google account's email is not verified. Please verify it with Google first."
BAD_TOKEN = "Google sign-in did not work. Please try again."
OFF = "Google sign-in is not available right now."
TAKEN = "This Google account is already connected to another account here."
LAST_METHOD = ("Google is the only way to log in to this account, so it cannot be disconnected. Ask the admin to set a password first.")

_req = None
_req_lock = threading.Lock()


def enabled() -> bool:
    return bool(WEB_CLIENT_ID)


def audiences() -> list[str]:
    return [c for c in [WEB_CLIENT_ID, IOS_CLIENT_ID, *EXTRA_CLIENT_IDS] if c]


def _request():
    """One HTTP session for fetching Google's public keys (google-auth caches them by their Cache-Control)."""
    global _req
    with _req_lock:
        if _req is None:
            import requests
            from google.auth.transport.requests import Request
            _req = Request(session=requests.Session())
        return _req


def _verify(token: str) -> dict:
    """The checked token's claims. Tests replace this function."""
    from google.oauth2 import id_token
    return id_token.verify_oauth2_token(token, _request(), audience=audiences())


def verify(token: str) -> dict:
    """Check an ID token -> {sub, email, name}. 503 when off, 422 when the token or the email is not good."""
    if not enabled():
        raise HTTPException(status_code=503, detail=OFF)
    if not token or len(token) > 4096:
        raise HTTPException(status_code=422, detail=BAD_TOKEN)
    try:
        claims = _verify(token)
    except Exception as e:   # wrong signature / audience / expired / malformed
        print(f"[google] token refused: {str(e)[:200]}", flush=True)
        raise HTTPException(status_code=422, detail=BAD_TOKEN)
    if claims.get("iss") not in ISSUERS or claims.get("aud") not in audiences() or not claims.get("sub"):
        raise HTTPException(status_code=422, detail=BAD_TOKEN)
    verified = claims.get("email_verified")
    if not (verified is True or str(verified).lower() == "true") or not claims.get("email"):
        raise HTTPException(status_code=422, detail=NOT_VERIFIED)
    return {"sub": str(claims["sub"]), "email": str(claims["email"]).strip().lower(), "name": claims.get("name") or ""}


def random_password_hash() -> str:
    import auth
    return auth.hash_password(secrets.token_urlsafe(32))
