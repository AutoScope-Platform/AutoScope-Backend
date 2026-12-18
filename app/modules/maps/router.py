"""Driving directions for the app's map (the server asks Google; see service.py)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.errors import error_responses
from app.core.ratelimit import rate_limit
from app.modules.maps import service

router = APIRouter(prefix="/maps", tags=["Maps"])


class RouteOut(BaseModel):
    polyline: str = Field(description="Google encoded polyline of the road route.")
    distance_m: int
    duration_s: int = Field(description="Drive time with current traffic where known.")


@router.get(
    "/route",
    response_model=RouteOut,
    dependencies=[Depends(rate_limit("maps-route", 60, 600))],
    responses=error_responses(422, 429, 503),
    summary="Driving route between two points",
)
def route(
    from_lat: float = Query(ge=-90, le=90),
    from_lng: float = Query(ge=-180, le=180),
    to_lat: float = Query(ge=-90, le=90),
    to_lng: float = Query(ge=-180, le=180),
) -> RouteOut:
    found = service.driving_route(from_lat, from_lng, to_lat, to_lng)
    return RouteOut(
        polyline=found.polyline, distance_m=found.distance_m, duration_s=found.duration_s
    )
