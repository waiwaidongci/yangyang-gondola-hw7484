from fastapi import HTTPException
from sqlalchemy import select

from src.constants.workflow import RunStatus
from src.models.review import Review
from src.models.run import Run
from src.services.audit import record
from src.services.runs import current_review
from src.utils.time import utc_stamp


def review_info(review):
    return {'run_id': review.run_id, 'decision': review.decision, 'note': review.note,
            'result_revision': review.result_revision, 'created_at': review.created_at}


def submit(session, run_id, payload, actor):
    run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
    if not run:
        raise LookupError('找不到运行')
    existing = session.get(Review, run_id)
    if run.status != RunStatus.COMPLETED or run.result is None:
        raise HTTPException(409, '仅可在计算成功完成且结果已发布后复核')
    if existing is not None and existing.result_revision == run.result_revision:
        raise HTTPException(409, '该结果版本已复核，请等待新的更正重算完成')
    if existing is None:
        review = Review(run_id=run_id, result_revision=run.result_revision, reviewer_id=actor.id,
                        decision=payload.decision, note=payload.note, created_at=utc_stamp())
        session.add(review)
    else:
        # The previous sign-off described a superseded worksheet; replace it.
        review = existing
        review.result_revision = run.result_revision
        review.reviewer_id = actor.id
        review.decision = payload.decision
        review.note = payload.note
        review.created_at = utc_stamp()
    record(session, 'review.' + payload.decision, run_id, actor.id)
    session.commit()
    return review_info(review)
