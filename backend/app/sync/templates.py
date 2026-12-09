"""Adaptive recipe templates: the shared contract between Brew Bench's engine and BeanLog.

BeanLog never runs the engine and never downloads or serves executable code. It holds a
versioned, *declarative* registry of the engine's recipe ids
(``data/brewbench_templates_v1.json``, generated from Brew Bench 8bf76a9 with the engine
and golden-fixture hashes recorded) and validates what a client reports about a brew:

* ``TemplateRef``: which template (``template_id``) at which ``engine_version``;
* ``TemplateInputs``: the inputs the engine was given (dose, roast, strength, ratio);
* ``CalculatedParameters``: what the engine calculated (temperature, water, finish time,
  grind clicks, steps), stored verbatim as an immutable snapshot (``brew_template_run``)
  so a historical brew stays reproducible even after the engine changes;
* the actual observation lives on the brew itself (dose, water, time, grind).

Compatibility: a client may report an engine version newer than the registry's; the
template id must still be known to the registry's family, and the snapshot is kept
as reported (``registry_engine_version`` tells which registry validated it). Unknown
template ids are rejected for mobile operations; historical imports keep them as source
values (``template_known = false``). docs/sync.md section 8.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

DATA = Path(__file__).with_name("data") / "brewbench_templates_v1.json"
MAX_STEPS = 40


class Template(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    template_id: str
    name: str
    group: Literal["hot", "iced"]
    kind: Literal["filter", "espresso"]
    dripper: str
    experimental: bool
    fixed_ratio: bool
    base_ratio_milli: int
    method: Literal["pour_over", "espresso", "other"]


class Registry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int
    engine: str
    engine_version: int
    source: dict[str, str]
    templates: tuple[Template, ...]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TemplateInputs(_Strict):
    dose_mg: int = Field(ge=1, le=2_000_000)
    roast: Literal["light", "medium"]
    strength: Optional[str] = Field(default=None, min_length=1, max_length=20)
    ratio_milli: Optional[int] = Field(default=None, ge=1, le=100_000)


class CalculatedStep(_Strict):
    kind: Literal["pour", "wait", "action"]
    t_s: int = Field(ge=0, le=172_800)
    to_mg: Optional[int] = Field(default=None, ge=0, le=50_000_000)


class CalculatedParameters(_Strict):
    water_temp_c: Optional[int] = Field(default=None, ge=0, le=100)
    water_mg: Optional[int] = Field(default=None, ge=1, le=50_000_000)
    finish_s: Optional[int] = Field(default=None, ge=1, le=172_800)
    grind_clicks: Optional[int] = Field(default=None, ge=0, le=1_000)
    steps: list[CalculatedStep] = Field(default_factory=list, max_length=MAX_STEPS)


class TemplateRun(_Strict):
    """What a mobile client reports for a brew made from an adaptive template."""

    template_id: str = Field(min_length=1, max_length=64)
    engine_version: int = Field(ge=1, le=1_000_000)
    inputs: TemplateInputs
    calculated: Optional[CalculatedParameters] = None


@lru_cache(maxsize=1)
def registry() -> Registry:
    return Registry.model_validate(json.loads(DATA.read_text(encoding="utf-8")))


def get_template(template_id: str) -> Optional[Template]:
    return next((t for t in registry().templates if t.template_id == template_id), None)


def known(template_id: str) -> bool:
    return get_template(template_id) is not None
