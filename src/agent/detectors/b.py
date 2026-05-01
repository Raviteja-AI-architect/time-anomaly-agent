# TODO(BRD: Group B — Unapproved Time, table truncated): fill in detection rules when BRD is updated
from uuid import UUID

from src.agent.detectors.types import AlertCandidate, DetectContext


async def detect_b(ctx: DetectContext, placement_id: UUID) -> list[AlertCandidate]:
    """Stub detector for Group B (Unapproved Time).

    The BRD section for this group is incomplete. This function intentionally
    raises NotImplementedError so that any caller treating it as a live detector
    fails loudly rather than silently returning no alerts.
    """
    raise NotImplementedError(
        "BRD: Group B — Unapproved Time, table truncated: detection rules are not yet defined. "
        "Fill in this detector when the BRD section is finalised."
    )
