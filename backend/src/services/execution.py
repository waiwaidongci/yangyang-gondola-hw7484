import json
import logging

from sqlalchemy import delete, select, update

from src.config.database import Session
from src.constants.workflow import RunStatus
from src.domain.project import compute
from src.models.checkpoint import RunCheckpoint
from src.models.dataset import Dataset
from src.models.run import Run
from src.services.audit import record

log = logging.getLogger(__name__)


class Superseded(Exception):
    """The attempt's revision is no longer the run's target revision."""

    def __init__(self, run_id, revision):
        super().__init__(f'运行 {run_id} 的版本 {revision} 已被更新的更正取代')
        self.run_id = run_id
        self.revision = revision


def recover_jobs():
    """Requeue work a dead worker left ``RUNNING``.

    Checkpoints are not touched, so a resumed attempt continues from the last
    origin that was fully written instead of starting the backtest over.
    """
    with Session.begin() as session:
        session.execute(update(Run).where(Run.status == RunStatus.RUNNING).values(status=RunStatus.QUEUED))


def _checkpoints(session, run_id):
    return {
        row.origin_date: {'origin': row.origin_date, 'prefix': row.prefix, 'targets': row.targets,
                          'forecasts': row.forecasts, 'model': row.model}
        for row in session.scalars(select(RunCheckpoint).where(RunCheckpoint.run_id == run_id))
    }


def claim():
    with Session.begin() as session:
        run = session.scalar(select(Run).where(Run.status == RunStatus.QUEUED)
                             .order_by(Run.id).limit(1).with_for_update(skip_locked=True))
        if run is None:
            return None
        run.status = RunStatus.RUNNING
        dataset = session.get(Dataset, run.dataset_id)
        run.target_revision = dataset.revision
        record(session, 'run.started', run.id)
        return {
            'run_id': run.id,
            'rows': dataset.rows,
            'settings': run.settings,
            'revision': dataset.revision,
            'checkpoints': _checkpoints(session, run.id),
        }


def _write_checkpoint(run_id, revision, origin, entry):
    with Session.begin() as session:
        run = session.get(Run, run_id)
        if run is None or run.target_revision != revision:
            raise Superseded(run_id, revision)
        row = session.get(RunCheckpoint, (run_id, origin))
        if row is None:
            session.add(RunCheckpoint(run_id=run_id, origin_date=origin, prefix=entry['prefix'],
                                      targets=entry['targets'], forecasts=entry['forecasts'],
                                      model=entry['model']))
        else:
            row.prefix = entry['prefix']
            row.targets = entry['targets']
            row.forecasts = entry['forecasts']
            row.model = entry['model']


def execute(job):
    """Compute a run and publish it only if its revision is still the newest."""
    run_id, revision = job['run_id'], job['revision']
    marker = {'checkpoint': lambda origin, entry: _write_checkpoint(run_id, revision, origin, entry)}
    try:
        computed = compute(job['rows'], job['settings'], job['checkpoints'], marker['checkpoint'])
        json.dumps(computed['result'], ensure_ascii=False, allow_nan=False)
    except Superseded:
        log.info('运行 %s 的版本 %s 已被取代，按最新版本重新排队', run_id, revision)
        _requeue(run_id, expected=RunStatus.RUNNING)
        return
    except ValueError as error:
        _fail(run_id, revision, str(error))
        return
    except Exception:
        log.exception('计算运行 %s 失败', run_id)
        _fail(run_id, revision, '计算遇到内部错误，请检查台账后重试。')
        return
    _publish(run_id, revision, computed)


def _publish(run_id, revision, computed):
    """Swap in the finished worksheet in one transaction.

    The run row is locked and its target revision re-read. If a newer correction
    arrived while this attempt was computing, the finished result is dropped and
    the run is queued again, so an older result can never overwrite a newer one.
    """
    with Session.begin() as session:
        run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if run is None:
            return
        dataset = session.get(Dataset, run.dataset_id)
        if run.target_revision != revision or dataset.revision != revision:
            session.execute(update(Run).where(Run.id == run_id).values(status=RunStatus.QUEUED))
            record(session, 'run.superseded', run_id)
            return
        run.status = RunStatus.COMPLETED
        run.result = computed['result']
        run.result_revision = revision
        run.stats = computed['stats']
        run.error = None
        # A sign-off from an older revision stays for the audit trail but no
        # longer counts as current; ``current_review`` compares revisions.
        session.execute(delete(RunCheckpoint).where(
            RunCheckpoint.run_id == run_id,
            RunCheckpoint.origin_date.not_in(list(computed['cache']))))
        record(session, 'run.completed', run_id)


def _requeue(run_id, expected):
    with Session.begin() as session:
        run = session.get(Run, run_id)
        if run is not None and run.status == expected:
            run.status = RunStatus.QUEUED
            record(session, 'run.requeued', run_id)


def _fail(run_id, revision, message):
    with Session.begin() as session:
        run = session.get(Run, run_id)
        if run is None:
            return
        if run.target_revision != revision:
            # A newer correction is waiting; this failure describes stale input.
            run.status = RunStatus.QUEUED
            record(session, 'run.requeued', run_id)
            return
        run.status = RunStatus.FAILED
        run.error = message
        record(session, 'run.failed', run_id)
