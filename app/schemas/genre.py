import uuid
from datetime import datetime

from typing import Literal

from pydantic import BaseModel, field_validator

from app.core.platforms import Platform


class GenreCreate(BaseModel):
    name: str
    platforms: list[Platform] | None = None

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Genre name cannot be empty")
        return v


class GenreUpdate(BaseModel):
    name: str | None = None
    platforms: list[Platform] | None = None

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("Genre name cannot be empty")
        return v


class GenreRead(BaseModel):
    id: uuid.UUID
    name: str
    platforms: list[Literal["web", "mobile", "tv"]] = ["mobile", "tv", "web"]
    created_at: datetime

    model_config = {"from_attributes": True}
