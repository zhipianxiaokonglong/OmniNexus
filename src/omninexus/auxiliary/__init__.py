"""Optional side-channel director plugin (emotion tags + semantic actions)."""

from omninexus.auxiliary.contract import AUXILIARY_CONTRACT_VERSION, AuxiliaryResult
from omninexus.auxiliary.director import AuxiliaryDirector
from omninexus.auxiliary.registry import build_auxiliary
from omninexus.auxiliary.store import AuxiliaryStore

__all__ = [
    "AUXILIARY_CONTRACT_VERSION",
    "AuxiliaryDirector",
    "AuxiliaryResult",
    "AuxiliaryStore",
    "build_auxiliary",
]
