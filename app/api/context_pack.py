"""Router API xem gói ngữ cảnh của chương."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app import context_pack
from app import pipeline as pipeline_module
from app import preset as preset_module
from app import storage
from app.api import _http_error

router = APIRouter()


def _resolve_role_budget(preset: dict[str, Any], role: str) -> int:
    budget_map = preset.get("context_budget_chars")
    if isinstance(budget_map, dict) and role in budget_map:
        return int(budget_map[role])
    return int(context_pack.DEFAULT_CONTEXT_BUDGET_CHARS[role])


def _packet_to_preview_sections(packet: context_pack.RolePacket) -> list[dict[str, Any]]:
    """Chuyển danh sách khối của RolePacket thành sections cho màn AI sẽ nhận gì."""
    sections: list[dict[str, Any]] = []
    seen_groups: set[str] = set()
    for blk in packet.blocks:
        seen_groups.add(blk.group)
        raw_dropped = blk.meta.get("dropped_items") if isinstance(blk.meta, dict) else None
        dropped_count = len(raw_dropped) if isinstance(raw_dropped, list) else 0
        if (
            blk.status == "dropped"
            and dropped_count == 0
            and blk.reason
            and blk.reason not in ("rỗng", "nhóm bắt buộc rỗng")
        ):
            dropped_count = 1
        sections.append(
            {
                "label": blk.label or blk.group,
                "chars": blk.chars,
                "status": blk.status,
                "required": not blk.droppable,
                "dropped_count": dropped_count,
                "text": blk.content,
            }
        )
    log_blocks = (
        packet.packet_log.get("blocks")
        if isinstance(packet.packet_log, dict)
        else None
    )
    if isinstance(log_blocks, list):
        for entry in log_blocks:
            if not isinstance(entry, dict):
                continue
            g_name = str(entry.get("group") or "")
            if not g_name or g_name in seen_groups:
                continue
            status = str(entry.get("status") or "dropped")
            if status not in context_pack.VALID_BLOCK_LOG_STATUSES:
                status = "dropped"
            reason = str(entry.get("reason") or "")
            dropped_count = (
                1
                if status == "dropped"
                and reason
                and reason not in ("rỗng", "nhóm bắt buộc rỗng")
                else 0
            )
            sections.append(
                {
                    "label": str(entry.get("label") or g_name),
                    "chars": int(entry.get("chars") or 0),
                    "status": status,
                    "required": not bool(entry.get("droppable")),
                    "dropped_count": dropped_count,
                    "text": "",
                }
            )
    return sections


def _build_prompt_preview_response(
    role: str,
    packet: context_pack.RolePacket | str,
    eff_preset: dict[str, Any],
) -> dict[str, Any]:
    budget = _resolve_role_budget(eff_preset, role)
    if isinstance(packet, str):
        text = packet
        sections: list[dict[str, Any]] = []
    else:
        text = packet.text
        sections = _packet_to_preview_sections(packet)
    return {
        "role": role,
        "text": text,
        "budget_chars": budget,
        "total_chars": len(text),
        "over_budget": len(text) > budget,
        "sections": sections,
    }


@router.get("/api/chapters/{chapter_id}/context_pack")
def build_context_pack(
    request: Request,
    chapter_id: int,
    role: str,
) -> dict[str, Any]:
    """Dựng và trả về gói ngữ cảnh của một chương theo vai AI."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        chapter = storage.get_chapter(connection, chapter_id)
        if chapter is None:
            raise _http_error(
                404,
                f"Không tìm thấy chương có id={chapter_id}.",
                code="er_not_found",
                params={"thing_key": "er_thing_chapter"},
            )

        if role == "outline":
            return context_pack.build_context_pack(
                connection,
                chapter_id=chapter_id,
                role="outline",
                outline=None,
                budget_chars=None,
            )

        book_id = int(chapter["book_id"])
        if role in ("brief", "draft"):
            plan = pipeline_module.get_chapter_plan(connection, chapter_id)
            if plan is None or not plan.get("approved_at"):
                raise _http_error(
                    409,
                    "Chương chưa có dàn ý đã duyệt. Lập và duyệt dàn ý trước.",
                    code="w_pack_need_outline",
                )
            eff_preset = preset_module.get_effective_preset(connection, book_id)
            if role == "brief":
                runs = pipeline_module.list_writing_runs(connection, chapter_id)
                latest_direction = runs[0]["direction"] if runs else None
                packet = pipeline_module.build_brief_packet(
                    connection,
                    chapter_id,
                    eff_preset,
                    direction=latest_direction,
                )
            else:
                packet = pipeline_module.build_draft_packet(
                    connection, chapter_id, plan["outline_json"], eff_preset
                )
            return _build_prompt_preview_response(role, packet, eff_preset)

        if role == "summarize":
            eff_preset = preset_module.get_effective_preset(connection, book_id)
            packet = pipeline_module.build_summarize_packet(
                connection, chapter_id, eff_preset
            )
            return _build_prompt_preview_response("summarize", packet, eff_preset)

        if role == "update_state":
            eff_preset = preset_module.get_effective_preset(connection, book_id)
            try:
                packet = pipeline_module.build_update_state_packet(
                    connection, chapter_id, eff_preset
                )
            except ValueError as err:
                raise HTTPException(status_code=409, detail=str(err)) from err
            return _build_prompt_preview_response("update_state", packet, eff_preset)

        raise HTTPException(status_code=400, detail=f"Vai không hợp lệ: '{role}'.")
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
