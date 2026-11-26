"""Paired expanding-window evaluation with resumable per-origin checkpoints.

Every origin is evaluated with the readings visible on that day only. A
checkpoint stores the origin's forecast list together with a fingerprint of the
visible prefix. A correction that changes a reading at or before the origin
invalidates the fingerprint and forces a recomputation; a correction that only
changes a target day's actual leaves the fingerprint intact, so the forecasts
are reused and only the scoring is redone.
"""

from dataclasses import dataclass
from hashlib import sha256
from math import isfinite, sqrt
from statistics import fmean
from struct import pack

from . import baseline
from .settings import DAYS_PER_WEEK
from .smoothing import HoltWinters

ENGINE = "expanding-origin-v1"
MODEL_KEYS = ("alpha", "beta", "gamma")


@dataclass(frozen=True)
class ForecastCheck:
    origin: str
    target: str
    step: int
    actual: float
    holt_winters: float
    seasonal_naive: float


@dataclass(frozen=True)
class OriginForecasts:
    origin: str
    index: int
    targets: tuple[str, ...]
    forecasts: tuple[tuple[float, float], ...]
    reused: bool


@dataclass(frozen=True)
class Evaluation:
    groups: list[OriginForecasts]
    model: HoltWinters
    cache: dict
    reused: int
    recomputed: int

    @property
    def stats(self) -> dict:
        return {"origins_reused": self.reused, "origins_recomputed": self.recomputed}


def prefix_hashes(values: list[float]) -> list[str]:
    """Hash chain where entry ``i`` fingerprints ``values[:i]``.

    Byte-level packing keeps the fingerprints stable across processes and JSON
    round trips, so a checkpoint survives a worker restart.
    """
    digest = sha256(ENGINE.encode())
    hashes = [digest.hexdigest()]
    for value in values:
        digest = sha256(digest.digest() + pack("<d", float(value)))
        hashes.append(digest.hexdigest())
    return hashes


def model_signature(options: dict, train_count: int) -> dict:
    """The model configuration a checkpoint was produced with.

    ``train_count`` is included because the initial fit depends on where the
    training block ends; identical readings with a different split must not
    reuse each other's forecasts.
    """
    return {**{key: options[key] for key in MODEL_KEYS}, "train_count": train_count}


def valid_forecasts(value) -> bool:
    if not isinstance(value, (list, tuple)) or len(value) != DAYS_PER_WEEK:
        return False
    for pair in value:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            return False
        if any(type(item) not in (int, float) or not isfinite(item) or item < 0 for item in pair):
            return False
    return True


def restore(stored, signature: dict, hashes: list[str], observations: list[dict],
            train_count: int) -> dict[str, dict]:
    """Keep checkpoints whose model and visible prefix still match today's data."""
    if not isinstance(stored, dict):
        return {}
    indexed = {}
    for index in range(train_count, len(observations)):
        if index + DAYS_PER_WEEK <= len(observations):
            indexed[observations[index - 1]["date"]] = index
    valid = {}
    for origin, entry in stored.items():
        index = indexed.get(origin)
        if index is None or not isinstance(entry, dict):
            continue
        if entry.get("model") != signature:
            continue
        targets = [observations[index + offset]["date"] for offset in range(DAYS_PER_WEEK)]
        if entry.get("prefix") != hashes[index] or entry.get("targets") != targets:
            continue
        if not valid_forecasts(entry.get("forecasts")):
            continue
        valid[origin] = entry
    return valid


def evaluate(observations: list[dict], train_count: int, options: dict,
             stored: dict | None = None, checkpoint=None) -> Evaluation:
    """Replay the expanding window, reusing checkpoints whose prefix is unchanged.

    ``checkpoint(origin_date, entry)`` is invoked after every newly computed
    origin so an interrupted recalculation resumes from its last good origin.
    """
    values = [row["liters"] for row in observations]
    signature = model_signature(options, train_count)
    hashes = prefix_hashes(values)
    known = restore(stored, signature, hashes, observations, train_count)
    active: dict[str, dict] = dict(known)
    reused = recomputed = 0
    groups: list[OriginForecasts] = []
    model = HoltWinters.fit(values[:train_count], options["alpha"], options["beta"], options["gamma"])

    for index in range(train_count, len(values)):
        if index + DAYS_PER_WEEK <= len(values):
            origin_date = observations[index - 1]["date"]
            targets = tuple(observations[index + offset]["date"] for offset in range(DAYS_PER_WEEK))
            reused_origin = origin_date in known
            if reused_origin:
                forecasts = tuple((pair[0], pair[1]) for pair in known[origin_date]["forecasts"])
                reused += 1
            else:
                forecasts = tuple(zip(model.week_ahead(), baseline.week_ahead(values, index)))
                entry = {"model": signature, "prefix": hashes[index], "targets": list(targets),
                         "forecasts": [list(pair) for pair in forecasts]}
                active[origin_date] = entry
                recomputed += 1
                if checkpoint is not None:
                    checkpoint(origin_date, entry)
            groups.append(OriginForecasts(origin_date, index, targets, forecasts, reused_origin))
        model.update(values[index])

    return Evaluation(groups, model, active, reused, recomputed)


def score(observations: list[dict], groups: list[OriginForecasts]) -> list[ForecastCheck]:
    """Pair each checkpoint with the current actuals and its seven targets."""
    checks = []
    for group in groups:
        for offset, (target, (hw, naive)) in enumerate(zip(group.targets, group.forecasts)):
            actual = observations[group.index + offset]["liters"]
            checks.append(ForecastCheck(group.origin, target, offset + 1, actual, hw, naive))
    return checks


def roll_origins(observations: list[dict], train_count: int, model: HoltWinters) -> list[ForecastCheck]:
    """Evaluate complete holdout weeks by advancing a caller-supplied model.

    The model is mutated exactly like the original expanding-window loop, so
    callers that need its final state can keep using it afterwards.
    """
    values = [row["liters"] for row in observations]
    checks = []
    for index in range(train_count, len(values)):
        if index + DAYS_PER_WEEK <= len(values):
            origin = observations[index - 1]["date"]
            for offset, (hw, naive) in enumerate(zip(model.week_ahead(), baseline.week_ahead(values, index))):
                target = observations[index + offset]
                checks.append(ForecastCheck(origin, target["date"], offset + 1, target["liters"], hw, naive))
        model.update(values[index])
    return checks


def error_summary(rows: list[ForecastCheck]) -> list[dict]:
    scopes = [("all", rows)] + [
        (f"day_{step}", [row for row in rows if row.step == step])
        for step in range(1, DAYS_PER_WEEK + 1)
    ]
    summary = []
    for scope, group in scopes:
        hw = [row.holt_winters - row.actual for row in group]
        naive = [row.seasonal_naive - row.actual for row in group]
        hw_mae = fmean(map(abs, hw))
        naive_mae = fmean(map(abs, naive))
        summary.append({
            "scope": scope,
            "samples": len(group),
            "hw_mae_liters": hw_mae,
            "naive_mae_liters": naive_mae,
            "mae_delta_liters": hw_mae - naive_mae,
            "hw_rmse_liters": sqrt(fmean(error ** 2 for error in hw)),
            "naive_rmse_liters": sqrt(fmean(error ** 2 for error in naive)),
            "hw_bias_liters": fmean(hw),
            "naive_bias_liters": fmean(naive),
        })
    return summary
