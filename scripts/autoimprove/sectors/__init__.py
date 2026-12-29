# [SECTOR: autoimprove/sectors] 3종 섹터 모듈 레지스트리.
from __future__ import annotations

from . import blog_post, shorts, shorts_story

SECTOR_MODULES = {
    "blog_post": blog_post,
    "shorts": shorts,
    "shorts_story": shorts_story,
}


def get_sector(name: str):
    if name not in SECTOR_MODULES:
        raise KeyError(f"알 수 없는 섹터: {name}")
    return SECTOR_MODULES[name]


def all_sectors() -> list:
    return [SECTOR_MODULES[n] for n in ("blog_post", "shorts", "shorts_story")]
