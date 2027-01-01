"""Đơn vị gói ngữ cảnh: ráp văn bản gửi cho AI theo ngân sách ký tự."""

from app.context_pack.builder import (
    ContextBlock,
    ContextBudgetError,
    DEFAULT_CONTEXT_BUDGET_CHARS,
    DRAFT_FORBIDDEN_BLOCK_GROUPS,
    ROLE_PACKET_SPECS,
    RolePacket,
    VALID_BLOCK_LOG_STATUSES,
    VALID_BLOCK_STABILITIES,
    VALID_CONTEXT_BLOCK_GROUPS,
    VALID_CONTEXT_PACK_ROLES,
    apply_cross_block_references,
    assemble_role_packet,
    build_context_pack,
    build_world_blocks_for_role,
    validate_role_packet_specs,
)
from app.context_pack.candidates import gather_candidates, render_brief_candidates

__all__ = [
    "ContextBlock",
    "ContextBudgetError",
    "DEFAULT_CONTEXT_BUDGET_CHARS",
    "DRAFT_FORBIDDEN_BLOCK_GROUPS",
    "ROLE_PACKET_SPECS",
    "RolePacket",
    "VALID_BLOCK_LOG_STATUSES",
    "VALID_BLOCK_STABILITIES",
    "VALID_CONTEXT_BLOCK_GROUPS",
    "VALID_CONTEXT_PACK_ROLES",
    "apply_cross_block_references",
    "assemble_role_packet",
    "build_context_pack",
    "build_world_blocks_for_role",
    "gather_candidates",
    "render_brief_candidates",
    "validate_role_packet_specs",
]
