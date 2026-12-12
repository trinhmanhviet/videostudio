"""Versioned fixtures: old regression tests exercise the exact skills their fake answers implement."""
from pathlib import Path

from videostudio import skill_loader


def pin_skills(output, version='1.1.0'):
    base = Path(output) / skill_loader.SNAPSHOT_FOLDER
    base.mkdir(exist_ok=True)
    for name in skill_loader.names():
        skill = skill_loader.archived(name, version)
        if skill is None:
            raise AssertionError(f'No archived {name}@{version}')
        skill_loader._write_copy(base, skill)
