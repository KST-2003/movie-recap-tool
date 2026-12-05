"""Plan credits vs bought credits (owner, 2026-12-05).

Three kinds of credits, all in credit-seconds (60 = 1 credit, credits.py):
  bought      = top-ups. Never expire, never frozen, usable at any time (also on a Free account that is not activated).
  activation  = the credits the Free plan's monthly activation gives (10). Spent first, removed when that month ends.
  plan        = what a Plus / Pro plan had left when it ended. FROZEN in users.held_credit_seconds: kept on the account (the admin sees
                it), never deleted, NOT usable while the account is a Free account that is not activated. Activating the Free plan
                (500 THB) or renewing a plan unfreezes it: it moves into users.credit_seconds and users.plan_credit_seconds says how much of
                that balance it is (spent after the activation credits, before the bought ones). When that Free month / plan ends again,
                what is left of it freezes again.
users.credit_seconds = activation + unfrozen plan + bought. The active plan's own monthly credits are still an allowance (charged_seconds),
not a balance: at the plan's end what the allowance had left in that calendar month becomes frozen plan credits (settle_paid_end).
Known leak (as before): a refunded video's credits come back as bought credits."""
from datetime import datetime, timezone

from sqlalchemy import case, func, select

import db
from db import AuditLog, CopyrightCheck, Job, Thumbnail, User, utcnow


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))


def take_values(spent: float) -> dict:
    """UPDATE values that take `spent` credit-seconds from a user: activation credits first, then unfrozen plan credits, then bought.
    (SQL SET expressions all read the row's OLD values, so the CASEs below see the balances before this spend.)"""
    act, pl = User.activation_credit_seconds, User.plan_credit_seconds
    return {
        "credit_seconds": User.credit_seconds - spent,
        "activation_credit_seconds": case((act > spent, act - spent), else_=0.0),
        "plan_credit_seconds": case((act >= spent, pl), (act + pl > spent, pl - (spent - act)), else_=0.0),
    }


def bought_seconds(u: User) -> float:
    return max(0.0, (u.credit_seconds or 0.0) - max(0.0, u.activation_credit_seconds or 0.0) - max(0.0, u.plan_credit_seconds or 0.0))


def freeze(u: User) -> float:
    """Move the unfrozen plan credits out of the spendable balance into the frozen pile. -> credit-seconds frozen."""
    part = min(max(0.0, u.plan_credit_seconds or 0.0), max(0.0, u.credit_seconds or 0.0))
    u.credit_seconds = max(0.0, (u.credit_seconds or 0.0) - part)
    u.plan_credit_seconds = 0.0
    u.held_credit_seconds = max(0.0, u.held_credit_seconds or 0.0) + part
    return part


def unfreeze(u: User) -> float:
    """Frozen plan credits become usable again (Free plan activated, or a plan renewed). -> credit-seconds unfrozen."""
    held = max(0.0, u.held_credit_seconds or 0.0)
    if held > 0:
        u.credit_seconds = max(0.0, u.credit_seconds or 0.0) + held
        u.plan_credit_seconds = max(0.0, u.plan_credit_seconds or 0.0) + held
        u.held_credit_seconds = 0.0
    return held


def _used_in_month_before(s, user_id: int, end: datetime) -> float:
    start = end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = select(func.coalesce(func.sum(Job.charged_seconds), 0.0)).where(Job.user_id == user_id, Job.created_at >= start, Job.created_at < end)
    t = select(func.coalesce(func.sum(Thumbnail.charged_seconds), 0.0)).where(Thumbnail.user_id == user_id, Thumbnail.created_at >= start,
                                                                               Thumbnail.created_at < end)
    c = select(func.coalesce(func.sum(CopyrightCheck.charged_seconds), 0.0)).where(CopyrightCheck.user_id == user_id, CopyrightCheck.created_at >= start,
                                                                                     CopyrightCheck.created_at < end)
    return float(s.execute(q).scalar_one()) + float(s.execute(t).scalar_one()) + float(s.execute(c).scalar_one())


def needs_settle(u: User) -> bool:
    """A Plus / Pro plan whose end date passed and whose leftover has not been frozen yet."""
    if u is None or u.is_admin or u.is_trial or getattr(u, "plan", None) not in ("plus", "pro"):
        return False
    end = _aware(u.expires_at)
    return end is not None and end <= utcnow() and _aware(u.plan_settled_end) != end


def settle_paid_end(s, u: User, end: datetime | None = None, actor: User | None = None) -> float:
    """The plan ended (at `end`, default its end date): what its credits had left that calendar month is frozen, and so is any unfrozen
    plan credit in the balance. An account whose Free plan is activated at that moment keeps using them (unfrozen again at once).
    Done once per end date. Caller commits. -> credit-seconds now frozen from this plan."""
    end = _aware(end or u.expires_at) or utcnow()
    monthly = max(0.0, float(u.monthly_minutes or 0)) * 60
    leftover = max(0.0, monthly - _used_in_month_before(s, u.id, end))
    u.held_credit_seconds = max(0.0, u.held_credit_seconds or 0.0) + leftover
    frozen = freeze(u) + leftover
    u.plan_settled_end = end
    import user_keys
    if user_keys.activated(u):
        unfreeze(u)
    who = actor or u
    s.add(AuditLog(admin_id=who.id, admin_email=who.email, action="plan.end", target_type="user", target_id=str(u.id), target_label=u.email,
                   details={"plan": u.plan, "ended": end.isoformat(), "credits_frozen": round(frozen / 60, 2),
                            "credits_on_hold": round((u.held_credit_seconds or 0.0) / 60, 2)}))
    print(f"[plan] user {u.id}: {u.plan} plan ended, {frozen / 60:.2f} plan credits frozen", flush=True)
    return frozen


def settle_if_due(user_id: int) -> bool:
    with db.Session() as s:
        u = s.get(User, user_id)
        if not needs_settle(u):
            return False
        settle_paid_end(s, u)
        s.commit()
        return True


def view(u: User) -> dict:
    """For /api/auth/me and the admin: the balances, in credits."""
    act = max(0.0, u.activation_credit_seconds or 0.0)
    pl = max(0.0, u.plan_credit_seconds or 0.0)
    return {"bought_credits": round(bought_seconds(u) / 60, 2), "activation_credits": round(act / 60, 2),
            "plan_credits": round(pl / 60, 2), "held_credits": round(max(0.0, u.held_credit_seconds or 0.0) / 60, 2)}
