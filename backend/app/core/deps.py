"""FastAPI dependencies shared across routers."""

from __future__ import annotations

from fastapi import Depends, Request

from app.config import AppConfig, Settings, get_config, get_settings
from app.falkor.client import FalkorClient


def settings_dep() -> Settings:
    return get_settings()


def config_dep() -> AppConfig:
    return get_config()


def falkor_dep(request: Request) -> FalkorClient:
    client: FalkorClient = request.app.state.falkor
    return client


__all__ = ["settings_dep", "config_dep", "falkor_dep", "Depends"]
