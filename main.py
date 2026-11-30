from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.gitred_backend.auth import router as auth_router
from src.gitred_backend.config import settings
from src.gitred_backend.routes import router as bff_router

app = FastAPI(title="GitRed Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Requested-With", "Authorization"],
)

app.include_router(auth_router)
app.include_router(bff_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}