from __future__ import annotations

from fastapi import Depends, APIRouter, Query

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import RoutingPolicyIn, RoutingPreviewIn
from nexus.core.router import MODES
from nexus.errors import NotFoundError, ValidationFailure
from nexus.storage.models import RoutingDecision, RoutingPolicy
from nexus.utils import utcnow

router = APIRouter(prefix="/routing", tags=["routing"], dependencies=[Auth])


@router.get("/modes")
def modes(services=Depends(get_services)):
    return [
        {
            "mode": mode,
            "description": {
                "balanced": "Default weighting across quality, reliability, latency and cost",
                "fast": "Strongly prefers low observed latency",
                "quality": "Strongly prefers benchmark scores and reliability",
                "low_resource": "Prefers models that fit available memory",
                "cost_efficient": "Prefers cheap or local execution",
                "local_only": "Only local components; never falls back to cloud",
                "cloud_only": "Only remote providers",
                "user_defined": "Uses the weights stored in a custom policy",
            }[mode],
            "weights": services.router.resolve_policy(mode)["weights"],
        }
        for mode in MODES
    ]


@router.get("/policies")
def list_policies(services=Depends(get_services)):
    with services.db.session() as session:
        rows = session.query(RoutingPolicy).order_by(RoutingPolicy.name).all()
        return [
            {
                "id": row.id,
                "name": row.name,
                "mode": row.mode,
                "weights": row.weights,
                "constraints": row.constraints,
                "is_default": row.is_default,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
            for row in rows
        ]


@router.put("/policies")
def upsert_policy(payload: RoutingPolicyIn, services=Depends(get_services)) -> dict:
    resolved = services.router.resolve_policy(payload.mode, payload.weights)
    with services.db.session() as session:
        row = session.query(RoutingPolicy).filter(RoutingPolicy.name == payload.name).one_or_none()
        if row is None:
            row = RoutingPolicy(name=payload.name)
            session.add(row)
        row.mode = payload.mode
        row.weights = resolved["weights"]
        row.constraints = payload.constraints
        if payload.is_default:
            session.query(RoutingPolicy).update({RoutingPolicy.is_default: False})
            row.is_default = True
        row.updated_at = utcnow()
        session.flush()
        session.refresh(row)
        result = {
            "id": row.id,
            "name": row.name,
            "mode": row.mode,
            "weights": row.weights,
            "constraints": row.constraints,
            "is_default": row.is_default,
        }
    services.audit("routing.policy", target=payload.name, detail={"mode": payload.mode})
    return result


@router.delete("/policies/{name}")
def delete_policy(name: str, services=Depends(get_services)) -> dict:
    with services.db.session() as session:
        row = session.query(RoutingPolicy).filter(RoutingPolicy.name == name).one_or_none()
        if row is None:
            raise NotFoundError(f"Policy '{name}' not found")
        if row.is_default:
            raise ValidationFailure("The default policy cannot be deleted; replace it instead")
        session.delete(row)
    services.audit("routing.policy.delete", target=name)
    return {"deleted": name}


@router.post("/preview")
def preview(payload: RoutingPreviewIn, services=Depends(get_services)) -> dict:
    decision = services.router.route(
        payload.capability,
        mode=payload.mode,
        constraints=payload.constraints,
        weights=payload.weights,
    )
    return decision.to_dict()


@router.get("/decisions")
def decisions(services=Depends(get_services), limit: int = Query(default=50, ge=1, le=500)):
    with services.db.session() as session:
        rows = (
            session.query(RoutingDecision)
            .order_by(RoutingDecision.id.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": row.id,
                "task_id": row.task_id,
                "subtask": row.subtask_key,
                "capability": row.capability,
                "provider": row.provider_name,
                "model": row.model_name,
                "score": row.score,
                "mode": row.mode,
                "explanation": row.explanation,
                "created_at": row.created_at,
            }
            for row in rows
        ]


@router.get("/feedback")
def feedback(services=Depends(get_services)) -> dict:
    return services.feedback.summary()
