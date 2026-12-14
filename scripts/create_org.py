"""Create the FIRST real organization, admin user and project(s) for a pilot clinic.

Production never auto-seeds an account, so you must run this once:

  python scripts/create_org.py --org "XX医疗美容" --email boss@clinic.com --name "张三" \
      --project-name "上海院 · 抗衰光电" --city 上海 --clinic "XX医疗美容上海院" \
      --brand "XX医美" --alias "XX医疗美容" --doctor "张某医师" \
      --domain clinic.com --competitor "竞品A" --competitor "竞品B"

The password is prompted (never put it on the command line).
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.core.database import Base, configure_database, get_session_factory  # noqa: E402
from backend.app.core.models import GeoProject, Membership, Organization, User  # noqa: E402
from backend.app.core.security import hash_password  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--org", required=True)
p.add_argument("--email", required=True)
p.add_argument("--name", required=True, help="admin full name")
p.add_argument("--project-name", required=True)
p.add_argument("--city", required=True)
p.add_argument("--clinic", required=True)
p.add_argument("--brand", required=True)
p.add_argument("--alias", action="append", default=[])
p.add_argument("--doctor", action="append", default=[])
p.add_argument("--domain", action="append", default=[])
p.add_argument("--competitor", action="append", default=[])
p.add_argument("--token-quota", type=int, default=2_000_000)
p.add_argument("--probe-quota", type=int, default=3000)
a = p.parse_args()

pw = getpass.getpass("Admin password (min 10 chars): ")
if len(pw) < 10 or pw != getpass.getpass("Repeat: "):
    raise SystemExit("Password too short or does not match.")

engine = configure_database(get_settings().database_url)
Base.metadata.create_all(bind=engine)
db = get_session_factory()()
email = a.email.strip().lower()
if db.scalar(select(User).where(User.email == email)):
    raise SystemExit(f"User {email} already exists.")

org = Organization(name=a.org, plan_tier="pilot", max_seats=10,
                   monthly_token_quota=a.token_quota, monthly_probe_quota=a.probe_quota)
user = User(email=email, full_name=a.name, password_hash=hash_password(pw), is_active=True)
db.add_all([org, user])
db.flush()
db.add(Membership(org_id=org.id, user_id=user.id, role="org_admin", allowed_project_ids=[]))
db.add(GeoProject(org_id=org.id, name=a.project_name, city=a.city, clinic_name=a.clinic,
                  brand_name=a.brand, brand_aliases=a.alias, doctor_names=a.doctor,
                  official_domains=a.domain, competitors=a.competitor))
db.commit()
print(f"Created org {org.id} ({a.org}), admin {email}, project '{a.project_name}'.")
