from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from src.config.database import Base


class RunCheckpoint(Base):
    """One finished backtest origin, kept so a recalculation can resume.

    ``prefix`` fingerprints the readings visible on that origin's day. A later
    correction that leaves the prefix intact lets the origin's forecasts be
    reused as-is; otherwise the row is recomputed.
    """

    __tablename__ = 'run_checkpoints'

    run_id: Mapped[int] = mapped_column(ForeignKey('analysis_runs.id'), primary_key=True)
    origin_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    prefix: Mapped[str] = mapped_column(String(64))
    targets: Mapped[list] = mapped_column(JSON)
    forecasts: Mapped[list] = mapped_column(JSON)
    model: Mapped[dict] = mapped_column(JSON)
