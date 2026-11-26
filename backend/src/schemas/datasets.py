from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, constr


class DatasetImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Annotated[str, constr(strip_whitespace=True, min_length=2, max_length=140)]
    csv: str = Field(min_length=5, max_length=600_000)


class DatasetInfo(BaseModel):
    id: int
    name: str
    checksum: str
    count: int
    revision: int


class CorrectionItem(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    liters: float = Field(ge=0, le=1_000_000)
    note: str = Field(default='', max_length=200)


class DatasetCorrectionCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    changes: list[CorrectionItem] = Field(min_length=1, max_length=500)
    note: str = Field(default='', min_length=2, max_length=500)


class CorrectionResult(BaseModel):
    dataset: DatasetInfo
    changes: list[dict]
    revision: int
    requeued_runs: list[int]


class CorrectionInfo(BaseModel):
    revision: int
    changes: list[dict]
    note: str
    created_at: str
