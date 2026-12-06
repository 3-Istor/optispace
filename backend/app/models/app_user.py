import uuid
from datetime import datetime

from sqlalchemy import Index, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.database import Base


class AppUser(Base):
    __tablename__ = "app_user"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # The token's `sub`: stable, unlike the e-mail address or the username.
    keycloak_sub: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str | None]
    display_name: Mapped[str | None]
    phone: Mapped[str | None]
    notify_push: Mapped[bool] = mapped_column(default=True)
    notify_in_app: Mapped[bool] = mapped_column(default=True)
    alert_device_offline: Mapped[bool] = mapped_column(default=True)
    alert_device_sealed: Mapped[bool] = mapped_column(default=True)
    # Copied from the token's groups on each request, to find who gets device alerts.
    is_fm: Mapped[bool] = mapped_column(default=False, server_default=false())
    # The token's organization alias, copied on each request; NULL for staff.
    organization: Mapped[str | None]
    # Personal calendar: an .ics URL read for busy slots (never returned), and the SHA-256 of the feed token.
    calendar_url: Mapped[str | None] = mapped_column(Text)
    calendar_provider: Mapped[str | None]  # outlook | google | apple | other
    feed_token_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=lambda: clock.now())
    # Written at most once per Paris day, by get_app_user.
    last_seen_at: Mapped[datetime | None]

    __table_args__ = (Index("uq_app_user_feed_token_hash", "feed_token_hash", unique=True),)
