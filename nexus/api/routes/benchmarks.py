from fastapi import APIRouter, Depends, Query

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import BenchmarkRunIn

router = APIRouter(prefix="/benchmarks", tags=["benchmarks"], dependencies=[Auth])


@router.get("/suites")
def suites(services=Depends(get_services)):
    return services.benchmarks.suites()


@router.post("/run")
async def run_benchmark(payload: BenchmarkRunIn, services=Depends(get_services)):
    return await services.benchmarks.run(
        suite_name=payload.suite,
        model_ids=payload.model_ids,
        category=payload.category,
        limit_models=payload.limit_models,
    )


@router.get("/results")
def results(
    services=Depends(get_services),
    suite: str | None = None,
    model: str | None = None,
    category: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict:
    return services.benchmarks.results(
        suite=suite, model=model, category=category, limit=limit
    )
