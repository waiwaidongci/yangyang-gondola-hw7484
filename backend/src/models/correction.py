from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.config.database import Base


class DatasetCorrection(Base):
    __tablename__ = 'dataset_corrections'

    # (dataset, revision) is the natural key: one correction entry per bump.
    dataset_id: Mapped[int] = mapped_column(ForeignKey('datasets.id'), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    changes: Mapped[list] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(Text, default='')
    created_by: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    created_at: Mapped[str] = mapped_column(String(32))
