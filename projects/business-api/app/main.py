import sys
from pathlib import Path

from fastapi import FastAPI

_BIZ_APP_DIR = str(Path(__file__).resolve().parent)
if _BIZ_APP_DIR not in sys.path:
    sys.path.insert(0, _BIZ_APP_DIR)

from biz_routers.cab import router as cab_router  # noqa: E402
from biz_routers.hospital import router as hospital_router  # noqa: E402
from biz_routers.other_industries import router as other_router  # noqa: E402


def create_app() -> FastAPI:
    """Modular Multi-Industry Sample Business API (Cab, Hospital, School, Shop, Hotel, etc.)."""
    app = FastAPI(
        title="Sample Multi-Industry Business API",
        version="0.3.0",
        description="Modular external business backends (Cab, Hospital, Shop, Hotel, School, RealEstate, Finance, Travel) with rich stateful test data.",
    )

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "business-api"}

    app.include_router(cab_router)
    app.include_router(hospital_router)
    app.include_router(other_router)

    return app


app = create_app()
