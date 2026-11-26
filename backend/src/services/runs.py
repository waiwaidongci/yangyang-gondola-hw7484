import math

from fastapi import HTTPException
from sqlalchemy import select

from src.constants.workflow import Decision, Role, RunStatus
from src.domain.project import SPEC
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.services.audit import record
from src.services.catalog import get_dataset
from src.services.queue import notify_worker
from src.utils.time import utc_stamp


def revision_status(session, run):
    """How the published result relates to the dataset's newest revision."""
    dataset = session.get(Dataset, run.dataset_id)
    return {
        'result_revision': run.result_revision,
        'dataset_revision': dataset.revision,
        'current': run.result_revision == dataset.revision,
        'recalculating': run.status in (RunStatus.QUEUED, RunStatus.RUNNING)
        and run.result is not None,
    }


def run_info(session, run, review):
    fields = ('id', 'label', 'dataset_id', 'created_at', 'status', 'settings')
    return {**{key: getattr(run, key) for key in fields},
            'decision': review.decision if review else None,
            **revision_status(session, run)}


def current_review(session, run):
    """The sign-off only counts while it matches the published revision."""
    review = session.get(Review, run.id)
    if review is None or review.result_revision != run.result_revision:
        return None
    return review


def list_runs(session, actor):
    statement = select(Run).order_by(Run.id.desc()).limit(100)
    listed = []
    for run in session.scalars(statement):
        review = current_review(session, run)
        if actor.role == Role.VIEWER and (review is None or review.decision != Decision.APPROVED):
            continue
        listed.append(run_info(session, run, review))
    return listed


def get_run(session, run_id, actor):
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError('找不到可查看的运行')
    review = current_review(session, run)
    if actor.role == Role.VIEWER and (review is None or review.decision != Decision.APPROVED):
        raise LookupError('找不到可查看的运行')
    return run, review


def validate_settings(settings):
    parameters = {item['key']: item for item in SPEC['settings']}
    if settings.keys() - parameters.keys():
        raise ValueError('存在本项目未定义的运行参数')
    checked = {}
    for key, parameter in parameters.items():
        value = settings.get(key, parameter['default'])
        if not math.isfinite(value) or not parameter['min'] <= value <= parameter['max']:
            raise ValueError(f"{parameter['label']}超出范围")
        if parameter['step'] == 1 and value != int(value):
            raise ValueError(f"{parameter['label']}必须是整数")
        checked[key] = int(value) if parameter['step'] == 1 else value
    return checked


def create_run(session, payload, actor):
    dataset = get_dataset(session, payload.dataset_id)
    run = Run(label=payload.label, dataset_id=payload.dataset_id, created_by=actor.id,
              created_at=utc_stamp(), status=RunStatus.QUEUED, settings=validate_settings(payload.settings),
              target_revision=dataset.revision)
    session.add(run)
    session.flush()
    record(session, 'run.queued', run.id, actor.id)
    session.commit()
    notify_worker()
    return run_info(session, run, None)


def export_table(session, run_id, key, actor):
    run, review = get_run(session, run_id, actor)
    if review is None or review.decision != Decision.APPROVED:
        raise HTTPException(409, '复核通过后可下载正式 CSV')
    for table in run.result['tables']:
        if table['key'] == key:
            return table
    raise LookupError('找不到结果表')
