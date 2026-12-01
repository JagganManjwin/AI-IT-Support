"""Request dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query, Request

from autoresolve.services import Services


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(_services)]
Limit = Annotated[int, Query(ge=1, le=500)]
