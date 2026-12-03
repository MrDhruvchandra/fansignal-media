from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, Field, HttpUrl

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
SceneText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=210)]
Platform = Literal["youtube", "instagram"]
VIDEO_ASSETS = {"vertical": "short.mp4", "long-form": "long.mp4"}
PUBLISH_FORMATS = {"youtube": VIDEO_ASSETS.keys(), "instagram": {"vertical", "post"}}


class Request(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    brand: ShortText
    topic: ShortText
    format: Literal["vertical", "post"] = "vertical"
    provider: Literal["template", "ollama", "openai"] = "template"
    brief: str = Field(min_length=1, max_length=2500)
    sources: list[HttpUrl] = Field(default_factory=list, max_length=8)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: ShortText
    caption: str = Field(min_length=1, max_length=1800)
    scenes: list[SceneText] = Field(min_length=1, max_length=6)
    hashtags: list[Annotated[str, StringConstraints(pattern=r"^#[\w]{1,30}$")]] = Field(max_length=6)
    upload_sound: ShortText | None = None


class Approval(BaseModel):
    facts: Literal[True]
    rights: Literal[True]
    original: Literal[True]
    synthetic_media: bool = False


class Schedule(BaseModel):
    platforms: list[Platform] = Field(min_length=1, max_length=2)
    due_at: str | None = None


class Pause(BaseModel):
    paused: bool
