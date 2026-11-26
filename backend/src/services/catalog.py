import hashlib
import json

from sqlalchemy import select

from src.constants.workflow import RunStatus
from src.domain.corrections import apply_changes
from src.domain.project import normalize_rows, SPEC
from src.models.correction import DatasetCorrection
from src.models.dataset import Dataset
from src.models.run import Run
from src.services.audit import record
from src.utils.csv_files import read_rows
from src.utils.time import utc_stamp


def overview(dataset):
    return {'id': dataset.id, 'name': dataset.name, 'checksum': dataset.checksum,
            'count': len(dataset.rows), 'revision': dataset.revision}


def list_datasets(session):
    return [overview(dataset) for dataset in session.scalars(select(Dataset).order_by(Dataset.id.desc()))]


def get_dataset(session, dataset_id):
    dataset = session.get(Dataset, dataset_id)
    if dataset is None:
        raise LookupError('找不到来源台账')
    return dataset


def _checksum(rows):
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def add_dataset(session, name, rows, owner):
    normalized = normalize_rows(rows)
    dataset = Dataset(name=name, rows=normalized, checksum=_checksum(normalized), revision=1, created_by=owner)
    session.add(dataset)
    session.flush()
    return dataset


def import_dataset(session, payload, owner):
    dataset = add_dataset(session, payload.name, read_rows(payload.csv, SPEC['columns']), owner)
    record(session, 'dataset.imported', dataset.id, owner)
    session.commit()
    return overview(dataset)


def corrections(session, dataset_id):
    dataset = get_dataset(session, dataset_id)
    return [
        {'revision': entry.revision, 'changes': entry.changes, 'note': entry.note,
         'created_at': entry.created_at}
        for entry in session.scalars(
            select(DatasetCorrection).where(DatasetCorrection.dataset_id == dataset.id)
            .order_by(DatasetCorrection.revision))
    ]


def correct_dataset(session, dataset_id, payload, actor):
    """Store a supplement correction and queue every run against it again.

    The dataset row is locked so revisions advance one at a time even when two
    shift handovers submit corrections together. Runs keep serving their last
    complete result until a recalculation against the new revision is published.
    """
    dataset = session.scalar(select(Dataset).where(Dataset.id == dataset_id).with_for_update())
    if dataset is None:
        raise LookupError('找不到来源台账')
    changes = [item.model_dump() if hasattr(item, 'model_dump') else dict(item) for item in payload.changes]
    updated, accepted = apply_changes(dataset.rows, changes)
    normalized = normalize_rows(updated)
    dataset.rows = normalized
    dataset.checksum = _checksum(normalized)
    dataset.revision += 1
    session.add(DatasetCorrection(dataset_id=dataset.id, revision=dataset.revision, changes=accepted,
                                  note=payload.note, created_by=actor.id, created_at=utc_stamp()))
    requeued = []
    for run in session.scalars(select(Run).where(Run.dataset_id == dataset.id).order_by(Run.id)):
        # Latch the newest revision for running jobs too: their next checkpoint
        # notices the mismatch and restarts against the latest readings.
        run.target_revision = dataset.revision
        if run.status != RunStatus.RUNNING:
            run.status = RunStatus.QUEUED
        run.error = None
        requeued.append(run.id)
        record(session, 'run.requeued', run.id, actor.id)
    record(session, 'dataset.corrected', dataset.id, actor.id)
    session.commit()
    return {
        'dataset': overview(dataset),
        'changes': accepted,
        'revision': dataset.revision,
        'requeued_runs': requeued,
    }
