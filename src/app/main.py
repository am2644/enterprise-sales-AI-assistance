from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.auth.router import router as auth_router
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableError,
)
from app.instructions.router import router as instructions_router
from app.proformas.router import router as proformas_router
from app.reports.router import router as reports_router

app = FastAPI(
    title="Enterprise Sales AI Assistant API",
    version="0.2.0",
    description=(
        "Phase 2: transactional proforma engine, concurrency/idempotency, "
        "and dynamic behavioral instructions"
    ),
)


@app.exception_handler(NotFoundError)
async def not_found_handler(_request: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ForbiddenError)
async def forbidden_handler(_request: Request, exc: ForbiddenError) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
async def conflict_handler(_request: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(UnprocessableError)
async def unprocessable_handler(
    _request: Request, exc: UnprocessableError
) -> JSONResponse:
    detail = exc.details if exc.details is not None else exc.message
    return JSONResponse(status_code=422, content={"detail": detail})


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(proformas_router, prefix="/api/v1")
app.include_router(instructions_router, prefix="/api/v1")
