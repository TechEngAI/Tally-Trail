"""Mock IReV FastAPI app. Only the health route exists until BE-19."""

from fastapi import FastAPI

app = FastAPI(title="TallyTrail mock IReV", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness check."""
    return {"status": "ok"}
