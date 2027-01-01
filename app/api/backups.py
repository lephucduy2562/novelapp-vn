"""Router API sao lưu và khôi phục dữ liệu (/api/backups)."""

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from app import backup
from app.api import _http_error

router = APIRouter()


@router.get("/api/backups")
def list_backups(request: Request) -> list[dict[str, Any]]:
    """Liệt kê danh sách các bản sao lưu hiện có (mới nhất trước)."""
    return backup.list_backups(database_path=request.app.state.database_path)


@router.post("/api/backups", status_code=201)
def create_backup(
    request: Request,
    include_config: bool = Body(False, embed=True),
) -> dict[str, Any]:
    """Tạo một bản sao lưu mới và trả về thông tin của bản vừa tạo."""
    db_path = request.app.state.database_path
    cfg_path = request.app.state.config_path
    backup_name = backup.create_backup(
        database_path=db_path,
        include_config=include_config,
        config_path=cfg_path,
    )
    items = backup.list_backups(database_path=db_path)
    for item in items:
        if item.get("backup_name") == backup_name:
            return item
    raise _http_error(
        500,
        "Không đọc lại được bản sao lưu vừa tạo.",
        code="cc_backup_verify_failed",
    )


@router.post("/api/backups/{backup_name}/restore")
def restore_backup(request: Request, backup_name: str) -> dict[str, Any]:
    """Khôi phục cơ sở dữ liệu từ một bản sao lưu (sau khi tự sao lưu bản hiện tại)."""
    db_path = request.app.state.database_path
    try:
        safety_backup_name = backup.restore_backup(
            backup_name=backup_name,
            database_path=db_path,
        )
        return {"safety_backup_name": safety_backup_name}
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
