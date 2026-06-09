"""
Pencil Production Line – Back End
==================================
Simulates the assembly of a wooden pencil:
  1. Graphite Core
  2. Wooden Body (two halves glued around the core)
  3. Eraser
  4. Eraser Holder (ferrule)

Stations
--------
ComponentMaker      → manufactures one component with a ~5% defect rate
QualityControl      → inspects each component; returns None if defective
AssemblyStation     → joins all four components into a pencil (~2% failure)
FinalInspection     → last check before packaging (~1% failure)
Packaging           → packs the pencil and increments shipped counter

Design mirrors the ball-pen backend from the reference but is adapted for
pencil-specific defect rules and part names.
"""

from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional

# ---------------------------------------------------------------------------
# Domain model
# ---------------------------------------------------------------------------

COMPONENT_NAMES = ["graphite_core", "wooden_body", "eraser", "ferrule"]


class Quality(Enum):
    OK = auto()
    DEFECTIVE = auto()


@dataclass
class Component:
    name: str
    serial: int
    quality: Quality = Quality.OK
    defect_reason: str = ""


@dataclass
class Pencil:
    serial: int
    components: dict[str, Component] = field(default_factory=dict)
    quality: Quality = Quality.OK
    defect_reason: str = ""

    def is_complete(self) -> bool:
        return all(name in self.components for name in COMPONENT_NAMES)


# ---------------------------------------------------------------------------
# Station hierarchy (Abstract Base Class)
# ---------------------------------------------------------------------------

class Station(ABC):
    """Every station gets an input and returns an output or None."""

    name: str

    @abstractmethod
    def process(self, item):
        ...


class ComponentMaker(Station):
    """Manufactures a single component type with a configurable defect rate."""

    DEFECT_REASONS = {
        "graphite_core": [
            "graphite too brittle",
            "core diameter out of tolerance",
            "air bubble in core",
        ],
        "wooden_body": [
            "wood grain split",
            "slot misaligned",
            "body diameter oversized",
        ],
        "eraser": [
            "eraser too hard",
            "eraser surface contaminated",
            "eraser undersized",
        ],
        "ferrule": [
            "ferrule crimping incomplete",
            "ferrule inner diameter too large",
            "ferrule surface scratched",
        ],
    }

    _serial = 0

    def __init__(self, component_name: str, defect_rate: float = 0.05):
        self.name = f"Maker-{component_name}"
        self.component_name = component_name
        self.defect_rate = defect_rate

    def process(self, _=None) -> Component:
        ComponentMaker._serial += 1
        quality = Quality.OK
        reason = ""
        if random.random() < self.defect_rate:
            quality = Quality.DEFECTIVE
            reason = random.choice(self.DEFECT_REASONS[self.component_name])
        return Component(
            name=self.component_name,
            serial=ComponentMaker._serial,
            quality=quality,
            defect_reason=reason,
        )


class QualityControl(Station):
    """Inspects a component; returns it if OK, None if defective."""

    def __init__(self, component_name: str):
        self.name = f"QC-{component_name}"
        self.component_name = component_name

    def process(self, component: Component) -> Optional[Component]:
        if component.quality == Quality.DEFECTIVE:
            return None          # discard
        return component         # passes


class AssemblyStation(Station):
    """Joins four components into a Pencil. ~2% assembly failure rate."""

    _serial = 0
    ASSEMBLY_FAILURE_RATE = 0.02

    def __init__(self):
        self.name = "Assembly"

    def process(self, components: dict[str, Component]) -> Optional[Pencil]:
        AssemblyStation._serial += 1
        pencil = Pencil(serial=AssemblyStation._serial, components=components)
        if random.random() < self.ASSEMBLY_FAILURE_RATE:
            pencil.quality = Quality.DEFECTIVE
            pencil.defect_reason = "assembly misalignment – graphite core off-center"
        return pencil


class FinalInspection(Station):
    """Last quality gate before packaging. ~1% catch rate."""

    FINAL_FAILURE_RATE = 0.01

    def __init__(self):
        self.name = "FinalInspection"

    def process(self, pencil: Pencil) -> Optional[Pencil]:
        if pencil.quality == Quality.DEFECTIVE:
            return None
        if random.random() < self.FINAL_FAILURE_RATE:
            pencil.quality = Quality.DEFECTIVE
            pencil.defect_reason = "final check – tip writing quality failed"
            return None
        return pencil


class Packaging(Station):
    """Packs a finished pencil. Increments shipped counter."""

    def __init__(self):
        self.name = "Packaging"
        self.shipped = 0

    def process(self, pencil: Pencil) -> Pencil:
        self.shipped += 1
        return pencil


# ---------------------------------------------------------------------------
# Production Line orchestrator
# ---------------------------------------------------------------------------

class ProductionLine:
    """
    Coordinates all stations:
      - Four parallel ComponentMaker → QC pairs feed bins (deque buffers).
      - AssemblyStation draws one component from each bin.
      - FinalInspection → Packaging completes the flow.
    """

    def __init__(self):
        self.makers = {n: ComponentMaker(n) for n in COMPONENT_NAMES}
        self.qcs    = {n: QualityControl(n) for n in COMPONENT_NAMES}
        self.bins: dict[str, deque[Component]] = {n: deque() for n in COMPONENT_NAMES}
        self.assembly   = AssemblyStation()
        self.final_insp = FinalInspection()
        self.packaging  = Packaging()

        # counters
        self.counts = {
            "made":     {n: 0 for n in COMPONENT_NAMES},
            "rejected": {n: 0 for n in COMPONENT_NAMES},
            "assembly_fail": 0,
            "final_fail":    0,
            "shipped":       0,
        }

    # ------------------------------------------------------------------
    def _fill_bins(self, target_each: int = 1) -> None:
        """Produce until every bin has at least target_each component."""
        while any(len(self.bins[n]) < target_each for n in COMPONENT_NAMES):
            for name in COMPONENT_NAMES:
                if len(self.bins[name]) < target_each:
                    comp = self.makers[name].process()
                    self.counts["made"][name] += 1
                    result = self.qcs[name].process(comp)
                    if result is None:
                        self.counts["rejected"][name] += 1
                    else:
                        self.bins[name].append(result)

    def _assemble_one(self) -> Optional[Pencil]:
        """Draw one component from each bin and attempt assembly."""
        components = {n: self.bins[n].popleft() for n in COMPONENT_NAMES}
        pencil = self.assembly.process(components)
        if pencil and pencil.quality == Quality.DEFECTIVE:
            self.counts["assembly_fail"] += 1
            return None
        return pencil

    # ------------------------------------------------------------------
    def run(self, target: int = 10, verbose: bool = True) -> dict:
        """Run the line until `target` pencils are shipped."""
        while self.packaging.shipped < target:
            self._fill_bins(target_each=1)
            pencil = self._assemble_one()
            if pencil is None:
                continue
            result = self.final_insp.process(pencil)
            if result is None:
                self.counts["final_fail"] += 1
                continue
            self.packaging.process(result)

            if verbose:
                print(
                    f"[SHIPPED #{self.packaging.shipped:>3}]  "
                    f"pencil serial {pencil.serial:>4}  |  "
                    f"made: {sum(self.counts['made'].values()):>4}  "
                    f"rejected: {sum(self.counts['rejected'].values()):>3}"
                )

        self.counts["shipped"] = self.packaging.shipped
        return self._report()

    def _report(self) -> dict:
        total_made     = sum(self.counts["made"].values())
        total_rejected = sum(self.counts["rejected"].values())
        return {
            "shipped":        self.counts["shipped"],
            "total_made":     total_made,
            "total_rejected": total_rejected,
            "assembly_fail":  self.counts["assembly_fail"],
            "final_fail":     self.counts["final_fail"],
            "yield_pct":      round(self.counts["shipped"] / total_made * 100, 1),
            "per_component":  dict(self.counts["made"]),
            "rejected_per_component": dict(self.counts["rejected"]),
        }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    random.seed(42)
    line = ProductionLine()
    report = line.run(target=20, verbose=True)

    print("\n" + "=" * 60)
    print("PRODUCTION REPORT")
    print("=" * 60)
    print(f"  Pencils shipped  : {report['shipped']}")
    print(f"  Components made  : {report['total_made']}")
    print(f"  QC rejected      : {report['total_rejected']}")
    print(f"  Assembly failures: {report['assembly_fail']}")
    print(f"  Final insp. fails: {report['final_fail']}")
    print(f"  Overall yield    : {report['yield_pct']}%")
    print("\n  Per-component breakdown:")
    for name in COMPONENT_NAMES:
        made     = report["per_component"][name]
        rejected = report["rejected_per_component"][name]
        print(f"    {name:<16}: made={made:>4}  rejected={rejected:>3}")
    print("=" * 60)
