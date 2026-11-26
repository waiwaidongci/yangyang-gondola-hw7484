from fastapi import APIRouter, Query

from src.controllers.dependencies import Actor, Db, Writer
from src.schemas.datasets import (CorrectionInfo, CorrectionResult, DatasetCorrectionCreate,
                                  DatasetImport, DatasetInfo)
from src.services.catalog import (correct_dataset, corrections, get_dataset, import_dataset,
                                  list_datasets, overview)
from src.services.queue import notify_worker

router = APIRouter(prefix='/datasets')


@router.get('', response_model=list[DatasetInfo])
def datasets(session: Db, actor: Actor):
    return list_datasets(session)


@router.get('/{dataset_id}')
def detail(dataset_id: int, session: Db, actor: Actor, offset: int = Query(0, ge=0),
           limit: int = Query(50, ge=1, le=200)):
    dataset = get_dataset(session, dataset_id)
    return {**overview(dataset), 'rows': dataset.rows[offset:offset + limit]}


@router.post('', response_model=DatasetInfo, status_code=201)
def insert(payload: DatasetImport, session: Db, actor: Writer):
    return import_dataset(session, payload, actor.id)


@router.get('/{dataset_id}/corrections', response_model=list[CorrectionInfo])
def correction_log(dataset_id: int, session: Db, actor: Actor):
    return corrections(session, dataset_id)


@router.post('/{dataset_id}/corrections', response_model=CorrectionResult, status_code=202)
def correct(dataset_id: int, payload: DatasetCorrectionCreate, session: Db, actor: Writer):
    result = correct_dataset(session, dataset_id, payload, actor)
    notify_worker()
    return result
