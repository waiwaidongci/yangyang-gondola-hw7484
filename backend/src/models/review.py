from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.config.database import Base


class Review(Base):
    """The sign-off for a run, bound to the result revision it approved.

    A newer revision leaves the row in place for the audit trail but stops it
    counting as current, so readers are never shown an approval that predates
    the worksheet they can download.
    """

    __tablename__ = 'reviews'

    run_id: Mapped[int] = mapped_column(ForeignKey('analysis_runs.id'), primary_key=True)
    result_revision: Mapped[int | None] = mapped_column(nullable=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    decision: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(32))
