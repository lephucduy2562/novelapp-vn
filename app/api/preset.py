"""Router API quản lý thiết lập sẵn (preset) chung và theo từng sách (/api/presets)."""

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from app import config as app_config
from app import preset as preset_module
from app import storage

router = APIRouter()


@router.get("/api/presets")
def get_preset(
    request: Request,
    book_id: int | None = None,
) -> dict[str, Any]:
    """Đọc thiết lập sẵn của cấp chung hoặc của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return preset_module.get_preset(connection, book_id=book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/presets")
def update_preset(
    request: Request,
    book_id: int | None = None,
    payload: dict[str, Any] = Body(...),
) -> Any:
    """Cập nhật toàn bộ khóa ghi đè của thiết lập sẵn cấp chung hoặc của một cuốn sách."""
    if (
        not isinstance(payload, dict)
        or "config_json" not in payload
        or not isinstance(payload.get("config_json"), dict)
    ):
        raise HTTPException(status_code=422, detail="Thiếu hoặc sai kiểu trường 'config_json'.")

    try:
        cfg = app_config.load_config(request.app.state.config_path)
    except (app_config.ConfigMissingError, app_config.ConfigError):
        cfg = None

    update_kwargs: dict[str, Any] = {}
    if "base_config_json" in payload:
        update_kwargs["base_config_json"] = payload["base_config_json"]

    connection = storage.open_database(request.app.state.database_path)
    try:
        return preset_module.update_preset(
            connection,
            book_id=book_id,
            config_json=payload["config_json"],
            config=cfg,
            **update_kwargs,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        if getattr(err, "_error_code", None) == "set_conflict":
            return JSONResponse(
                status_code=409,
                content={
                    "detail": str(err),
                    "code": "set_conflict",
                    "params": {
                        "scope": getattr(err, "_scope_label", "Thiết lập chung"),
                        "time": getattr(err, "_updated_time", ""),
                    },
                    "config_json": getattr(err, "_current_config_json", {}),
                },
            )
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
