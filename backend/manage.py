"""Admin commands:
  python manage.py create-user EMAIL PASSWORD [--minutes N] [--monthly N] [--admin | --superadmin]
  python manage.py set-role EMAIL user|admin|superadmin   # the only way to make a superadmin (the dashboard cannot)
  python manage.py set-minutes EMAIL N        # daily allowance
  python manage.py set-monthly EMAIL N        # monthly allowance
  python manage.py set-budget THB             # what is left in the Google billing account (turns the money gate on); 'off' turns it off
  python manage.py deactivate EMAIL | activate EMAIL
  python manage.py users                      # list users and today's usage
  python manage.py cleanup                    # delete expired local files now
  python manage.py download-nara [--from DIR] # Nara Mini voices (Standard, our CPU) into NARA_MODEL_DIR: only onnx/<4 voices>/* +
                                              # LICENSE + NOTICE (~0.75 GB, never the 2.8 GB repo); --from copies a local copy instead
                                              # (e.g. ../research/models/nara-mini-v1) with hard links where possible"""
import sys

from sqlalchemy import select

import auth
import storage
from config import DEFAULT_DAILY_MINUTES, DEFAULT_MONTHLY_MINUTES
from db import Session, User, used_seconds_month, used_seconds_today


def download_nara(args) -> int:
    import os
    import shutil

    import nara_tts
    dest = nara_tts.model_dir()
    files = [f"onnx/{v}/{f}" for v in nara_tts.VOICE_IDS for f in nara_tts.FILES] + ["LICENSE", "NOTICE"]
    src = args[args.index("--from") + 1] if "--from" in args else None
    for rel in files:
        target = os.path.join(dest, rel)
        if os.path.isfile(target) and (not src or os.path.getsize(target) == os.path.getsize(os.path.join(src, rel))):
            print(f"  have {rel}")
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if src:
            try:
                os.link(os.path.join(src, rel), target + ".part")
            except OSError:
                shutil.copyfile(os.path.join(src, rel), target + ".part")
        else:
            from huggingface_hub import hf_hub_download
            got = hf_hub_download(nara_tts.HF_REPO, rel, revision=nara_tts.HF_REVISION)
            shutil.copyfile(got, target + ".part")
        os.replace(target + ".part", target)
        print(f"  got  {rel} ({os.path.getsize(target) / 1e6:.0f} MB)")
    print(f"Nara voices ready in {dest}: {', '.join(nara_tts.available()) or 'none (check onnxruntime / numpy)'}")
    return 0


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    cmd, args = argv[0], argv[1:]
    if cmd == "download-nara":
        return download_nara(args)
    with Session() as s:
        if cmd == "create-user":
            email, password = args[0].lower(), args[1]
            minutes = int(args[args.index("--minutes") + 1]) if "--minutes" in args else DEFAULT_DAILY_MINUTES
            monthly = int(args[args.index("--monthly") + 1]) if "--monthly" in args else DEFAULT_MONTHLY_MINUTES
            s.add(User(email=email, password_hash=auth.hash_password(password), daily_minutes=minutes, monthly_minutes=monthly, is_admin="--admin" in args or "--superadmin" in args, is_superadmin="--superadmin" in args))
            s.commit()
            print(f"created {email} ({minutes} min/day, {monthly} min/month)")
        elif cmd in ("set-minutes", "set-monthly", "deactivate", "activate"):
            user = s.execute(select(User).where(User.email == args[0].lower())).scalar_one_or_none()
            if not user:
                print("no such user")
                return 1
            if cmd == "set-minutes":
                user.daily_minutes = int(args[1])
            elif cmd == "set-monthly":
                user.monthly_minutes = int(args[1])
            else:
                user.is_active = cmd == "activate"
            s.commit()
            print("ok")
        elif cmd == "set-role":
            user = s.execute(select(User).where(User.email == args[0].lower())).scalar_one_or_none()
            if not user or len(args) < 2 or args[1] not in ("user", "admin", "superadmin"):
                print("usage: set-role EMAIL user|admin|superadmin (user must exist)")
                return 1
            user.is_admin = args[1] in ("admin", "superadmin")
            user.is_superadmin = args[1] == "superadmin"
            s.commit()
            print(f"{user.email} is now {args[1]}")
        elif cmd == "set-budget":
            from admin import settings as S
            if args[0] == "off":
                S.update(budget_enabled=False)
            else:
                S.update(budget_thb=float(args[0]), budget_enabled=True)
            print("budget", S.view()["budget_thb"], "enabled" if S.budget_enabled() else "off")
        elif cmd == "users":
            for u in s.execute(select(User).order_by(User.id)).scalars():
                print(f"{u.id:>4} {u.email:<35} {u.daily_minutes:>4} min/day  used today {used_seconds_today(s, u.id) / 60:5.1f} min"
                      f"  | {u.monthly_minutes:>5} min/month  used {used_seconds_month(s, u.id) / 60:6.1f}"
                      f"{'  superadmin' if u.is_superadmin else '  admin' if u.is_admin else ''}{'' if u.is_active else '  DISABLED'}")
        elif cmd == "cleanup":
            print(f"removed {storage.cleanup()} file(s)")
        else:
            print(__doc__)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
