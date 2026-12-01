from __future__ import annotations
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.config import PROJECT_NAME
from app.db import CommittedConflict
from app.routers import credentials, devices, handshake, lamps, rollbacks, rotate, rules, sessions, verify
from app.seed import seed_if_empty

seed_if_empty()

app = FastAPI(title=PROJECT_NAME)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
for mod in (devices, sessions, credentials, handshake, rollbacks, lamps, rotate, verify, rules):
    app.include_router(mod.router, prefix="/api")


@app.exception_handler(CommittedConflict)
def _committed_conflict(request: Request, exc: CommittedConflict):
    return JSONResponse(status_code=409, content={"detail": exc.detail})


@app.get("/api/健康")
def health_check():
    return {"产品": PROJECT_NAME, "状态": "正常"}
