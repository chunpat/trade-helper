from fastapi import APIRouter
from .risk_control import router as risk_control_router
from .market import router as market_router
from .auth import router as auth_router
from .dashboard import router as dashboard_router
from .market_insight import router as market_insight_router
from .polymarket import router as polymarket_router
from .notifications import router as notifications_router
from .strategy349 import router as strategy349_router

router = APIRouter()

router.include_router(risk_control_router)
router.include_router(market_router)
router.include_router(auth_router)
router.include_router(dashboard_router)
router.include_router(market_insight_router)
router.include_router(polymarket_router)
router.include_router(notifications_router)
router.include_router(strategy349_router)

# Add other routers here as the application grows
# router.include_router(some_other_router)
