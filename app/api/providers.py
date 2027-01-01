"""Router API cài đặt nhà cung cấp AI (/api/providers, /api/models)."""

import time
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from app import ai_gateway
from app import config as app_config
from app import preset as preset_module
from app import storage
from app.api import _http_error, _tag_error

router = APIRouter()


def _scrub_secret(text: str, secret: str) -> str:
    if not text:
        return ""
    if secret and secret in text:
        return text.replace(secret, "***")
    return text


def _collect_all_secrets(cfg: dict[str, Any] | None, extra: str = "") -> list[str]:
    secrets: list[str] = []
    if extra.strip():
        secrets.append(extra.strip())
    if isinstance(cfg, dict):
        for p in cfg.get("provider", []):
            if isinstance(p, dict):
                k = str(p.get("api_key", "") or "").strip()
                if k:
                    secrets.append(k)
    return secrets


def _scrub_all(text: str, secrets: list[str]) -> str:
    out = str(text or "")
    for s in secrets:
        out = _scrub_secret(out, s)
    return out


def _safe_load_config(config_path: Any) -> dict[str, Any] | None:
    try:
        return app_config.load_config(config_path)
    except (app_config.ConfigMissingError, app_config.ConfigError):
        return None


def _get_model_usage(request: Request, cfg: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    connection = storage.open_database(request.app.state.database_path)
    try:
        return preset_module.list_model_usage(connection, cfg)
    finally:
        connection.close()


def _extract_chat_provider_payload(
    cfg: dict[str, Any],
    usage_map: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    chat_model = str(cfg.get("defaults", {}).get("chat_model", ""))
    model_info = None
    for m in cfg.get("model", []):
        if isinstance(m, dict) and m.get("name") == chat_model:
            model_info = m
            break
    if not model_info:
        raise _tag_error(
            app_config.ConfigError(f"Không tìm thấy cấu hình cho model '{chat_model}'."),
            "er_model_missing",
            {"model": chat_model},
        )

    provider_name = str(model_info.get("provider", ""))
    provider_info = None
    for p in cfg.get("provider", []):
        if isinstance(p, dict) and p.get("name") == provider_name:
            provider_info = p
            break
    if not provider_info:
        raise _tag_error(
            app_config.ConfigError(f"Không tìm thấy nhà cung cấp '{provider_name}'."),
            "er_model_missing",
            {"model": provider_name},
        )

    raw_key = str(provider_info.get("api_key", "") or "")
    max_tokens = int(model_info["max_output_tokens"])
    model_names = [
        m["name"]
        for m in cfg.get("model", [])
        if isinstance(m, dict) and isinstance(m.get("name"), str) and m["name"]
    ]

    providers_list = [
        {
            "name": str(p.get("name", "")),
            "base_url": str(p.get("base_url", "")),
            "api_key_hint": app_config.mask_api_key(str(p.get("api_key", "") or "")),
        }
        for p in cfg.get("provider", [])
        if isinstance(p, dict) and isinstance(p.get("name"), str) and p.get("name")
    ]
    resolved_usage = usage_map if isinstance(usage_map, dict) else {}
    models_list = [
        {
            "name": str(m.get("name", "")),
            "provider": str(m.get("provider", "")),
            "max_output_tokens": int(m["max_output_tokens"]),
            "used_by": list(resolved_usage.get(str(m.get("name", "")), [])),
        }
        for m in cfg.get("model", [])
        if isinstance(m, dict) and isinstance(m.get("name"), str) and m.get("name")
    ]

    return {
        "configured": True,
        "name": provider_name,
        "base_url": str(provider_info.get("base_url", "")),
        "api_key_hint": app_config.mask_api_key(raw_key),
        "chat_model": chat_model,
        "max_output_tokens": max_tokens,
        "model_names": model_names,
        "providers": providers_list,
        "models": models_list,
        "default_role_models": dict(cfg.get("defaults", {}).get("role_models") or {}),
    }


def _find_saved_provider(cfg: dict[str, Any] | None, name: str) -> dict[str, Any] | None:
    if not isinstance(cfg, dict) or not name:
        return None
    for p in cfg.get("provider", []):
        if isinstance(p, dict) and p.get("name") == name:
            return p
    return None


@router.get("/api/providers")
def get_provider_settings(request: Request) -> dict[str, Any]:
    """Lấy thông tin nhà cung cấp AI và danh sách model (không trả api_key)."""
    config_path = request.app.state.config_path
    try:
        cfg = app_config.load_config(config_path)
    except app_config.ConfigMissingError:
        return {"configured": False}
    except app_config.ConfigError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err

    try:
        usage_map = _get_model_usage(request, cfg)
        return _extract_chat_provider_payload(cfg, usage_map)
    except app_config.ConfigError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


@router.put("/api/providers")
def update_provider_settings(
    request: Request,
    name: str = Body("", embed=True),
    base_url: str = Body("", embed=True),
    api_key: str = Body("", embed=True),
    chat_model: str = Body("", embed=True),
    max_output_tokens: int = Body(8192, embed=True),
) -> dict[str, Any]:
    """Cập nhật và lưu cấu hình nhà cung cấp cho model chat mặc định."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        current_cfg = _safe_load_config(config_path)
        secrets = _collect_all_secrets(current_cfg, api_key)
        try:
            updated_cfg = app_config.set_chat_provider(
                current_cfg,
                name=name,
                base_url=base_url,
                api_key=api_key,
                chat_model=chat_model,
                max_output_tokens=max_output_tokens,
            )
            app_config.save_config(updated_cfg, path=config_path)
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            raise _http_error(400, _scrub_all(str(err), secrets), code=code, params=params) from err

    usage_map = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, usage_map)


@router.post("/api/providers")
def _create_provider(
    request: Request,
    name: str = Body("", embed=True),
    base_url: str = Body("", embed=True),
    api_key: str = Body("", embed=True),
) -> dict[str, Any]:
    """Thêm nhà cung cấp AI mới (không ghi đè nhà cung cấp đã có)."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        try:
            current_cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(409, "Chưa cài nhà cung cấp AI.", code="er_ai_not_set") from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        secrets = _collect_all_secrets(current_cfg, api_key)
        try:
            updated_cfg = app_config.add_provider(
                current_cfg,
                name=name,
                base_url=base_url,
                api_key=api_key,
            )
            app_config.save_config(updated_cfg, path=config_path)
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            status = 409 if code == "cd_provider_dup" else 400
            raise _http_error(status, _scrub_all(str(err), secrets), code=code, params=params) from err

    usage_map = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, usage_map)


@router.put("/api/providers/{provider_name}")
def _update_named_provider(
    request: Request,
    provider_name: str,
    base_url: str | None = Body(None, embed=True),
    api_key: str = Body("", embed=True),
    new_name: str | None = Body(None, embed=True),
) -> dict[str, Any]:
    """Sửa thông tin một nhà cung cấp AI (api_key rỗng giữ khóa cũ; new_name đổi tên và cập nhật model)."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        try:
            current_cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(409, "Chưa cài nhà cung cấp AI.", code="er_ai_not_set") from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        secrets = _collect_all_secrets(current_cfg, api_key)
        try:
            updated_cfg = app_config.edit_provider(
                current_cfg,
                name=provider_name,
                base_url=base_url,
                api_key=api_key,
                new_name=new_name,
            )
            app_config.save_config(updated_cfg, path=config_path)
        except LookupError as err:
            raise _http_error(
                404,
                _scrub_all(str(err), secrets),
                code=getattr(err, "_error_code", "er_not_found"),
                params=getattr(err, "_error_params", None),
            ) from err
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            status = 409 if code == "cd_provider_dup" else 400
            raise _http_error(status, _scrub_all(str(err), secrets), code=code, params=params) from err

    usage_map = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, usage_map)


@router.delete("/api/providers/{provider_name}")
def _delete_named_provider(
    request: Request,
    provider_name: str,
) -> dict[str, Any]:
    """Xóa một nhà cung cấp AI nếu không còn model nào dùng."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        try:
            current_cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(409, "Chưa cài nhà cung cấp AI.", code="er_ai_not_set") from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        secrets = _collect_all_secrets(current_cfg)
        try:
            updated_cfg = app_config.remove_provider(current_cfg, name=provider_name)
            app_config.save_config(updated_cfg, path=config_path)
        except LookupError as err:
            raise _http_error(
                404,
                _scrub_all(str(err), secrets),
                code=getattr(err, "_error_code", "er_not_found"),
                params=getattr(err, "_error_params", None),
            ) from err
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            status = 409 if code == "cd_provider_in_use" else 400
            raise _http_error(status, _scrub_all(str(err), secrets), code=code, params=params) from err

    usage_map = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, usage_map)


@router.post("/api/models")
def _create_model(
    request: Request,
    name: str = Body("", embed=True),
    provider: str = Body("", embed=True),
    max_output_tokens: int = Body(8192, embed=True),
) -> dict[str, Any]:
    """Thêm model AI mới."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        try:
            current_cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(409, "Chưa cài nhà cung cấp AI.", code="er_ai_not_set") from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        secrets = _collect_all_secrets(current_cfg)
        try:
            updated_cfg = app_config.add_model(
                current_cfg,
                name=name,
                provider=provider,
                max_output_tokens=max_output_tokens,
            )
            app_config.save_config(updated_cfg, path=config_path)
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            status = 409 if code == "cd_model_dup" else 400
            raise _http_error(status, _scrub_all(str(err), secrets), code=code, params=params) from err

    usage_map = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, usage_map)


@router.put("/api/models")
def _update_model(
    request: Request,
    name: str = Body("", embed=True),
    provider: str = Body("", embed=True),
    max_output_tokens: int = Body(8192, embed=True),
) -> dict[str, Any]:
    """Sửa nhà cung cấp và số chữ ra tối đa của một model."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        try:
            current_cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(409, "Chưa cài nhà cung cấp AI.", code="er_ai_not_set") from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        secrets = _collect_all_secrets(current_cfg)
        try:
            updated_cfg = app_config.edit_model(
                current_cfg,
                name=name,
                provider=provider,
                max_output_tokens=max_output_tokens,
            )
            app_config.save_config(updated_cfg, path=config_path)
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            raise _http_error(400, _scrub_all(str(err), secrets), code=code, params=params) from err

    usage_map = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, usage_map)


@router.delete("/api/models")
def _delete_model(
    request: Request,
    name: str,
) -> dict[str, Any]:
    """Xóa một model nếu không phải mặc định, không là embedding_model, không có vai nào dùng."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        try:
            current_cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(409, "Chưa cài nhà cung cấp AI.", code="er_ai_not_set") from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        secrets = _collect_all_secrets(current_cfg)
        usage_map = _get_model_usage(request, current_cfg)
        try:
            updated_cfg = app_config.remove_model(
                current_cfg,
                name=name,
                used_by=usage_map.get(name, []),
            )
            app_config.save_config(updated_cfg, path=config_path)
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            status = 409 if code == "cd_model_in_use" else 400
            raise _http_error(status, _scrub_all(str(err), secrets), code=code, params=params) from err

    new_usage = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, new_usage)


@router.put("/api/models/default")
def _update_default_model(
    request: Request,
    name: str = Body("", embed=True),
) -> dict[str, Any]:
    """Đổi model mặc định (defaults.chat_model)."""
    config_path = request.app.state.config_path
    with app_config._CONFIG_LOCK:
        try:
            current_cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(409, "Chưa cài nhà cung cấp AI.", code="er_ai_not_set") from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        secrets = _collect_all_secrets(current_cfg)
        try:
            updated_cfg = app_config.set_default_model(current_cfg, name=name)
            app_config.save_config(updated_cfg, path=config_path)
        except (ValueError, app_config.ConfigError) as err:
            code = getattr(err, "_error_code", None)
            params = getattr(err, "_error_params", None)
            raise _http_error(400, _scrub_all(str(err), secrets), code=code, params=params) from err

    usage_map = _get_model_usage(request, updated_cfg)
    return _extract_chat_provider_payload(updated_cfg, usage_map)


@router.post("/api/providers/list_models")
def _list_provider_models(
    request: Request,
    payload: dict[str, Any] | None = Body(default=None),
) -> dict[str, Any]:
    """Lấy danh sách model từ GET {base_url}/models bằng giá trị đang gõ (hoặc khóa đã lưu)."""
    body = payload if isinstance(payload, dict) else {}
    req_name = str(body.get("name") or "").strip()
    req_url = str(body.get("base_url") or "").strip()
    req_key = str(body.get("api_key") or "").strip()

    saved_cfg = _safe_load_config(request.app.state.config_path)
    saved_prov = _find_saved_provider(saved_cfg, req_name)

    base_url = req_url or (str(saved_prov.get("base_url", "")) if saved_prov else "")
    api_key = req_key if req_key != "" else (str(saved_prov.get("api_key", "") or "").strip() if saved_prov else "")
    secrets = _collect_all_secrets(saved_cfg, req_key)
    display_name = req_name or "nhà cung cấp AI"

    if not base_url or not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise _http_error(
            400,
            "Địa chỉ nhà cung cấp phải bắt đầu bằng http:// hoặc https://.",
            code="cd_url_invalid",
        )
    if not api_key.strip():
        raise _http_error(409, "Chưa nhập khóa API.", code="qa_no_key")

    try:
        names = ai_gateway.list_models(
            base_url=base_url,
            api_key=api_key,
            transport=request.app.state.ai_transport,
        )
    except ai_gateway.AIGatewayError as err:
        raise _http_error(
            502,
            _scrub_all(str(err), secrets),
            code="cd_model_list_fail",
            params={"name": display_name},
            error_kind=err.error_kind,
        ) from err

    return {"model_names": [_scrub_all(name, secrets) for name in names]}


@router.post("/api/providers/check_connection")
def check_connection(
    request: Request,
    payload: dict[str, Any] | None = Body(default=None),
) -> dict[str, Any]:
    """Thử kết nối tới nhà cung cấp AI bằng cấu hình đã lưu hoặc giá trị đang gõ (không ghi file)."""
    body = payload if isinstance(payload, dict) else {}
    req_name = str(body.get("name") or "").strip() if body.get("name") is not None else ""
    req_url = str(body.get("base_url") or "").strip() if body.get("base_url") is not None else ""
    req_key = str(body.get("api_key") or "").strip() if body.get("api_key") is not None else ""
    req_model = str(body.get("model") or "").strip() if body.get("model") is not None else ""

    has_draft_provider = bool(req_name or req_url or req_key)
    config_path = request.app.state.config_path

    if not has_draft_provider:
        try:
            cfg = app_config.load_config(config_path)
        except app_config.ConfigMissingError as err:
            raise _http_error(
                409,
                "Chưa cài nhà cung cấp AI. Hãy điền và lưu thông tin nhà cung cấp trước.",
                code="er_ai_not_set",
            ) from err
        except app_config.ConfigError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

        target_model = req_model or str(cfg.get("defaults", {}).get("chat_model", ""))
        provider_name = ""
        for m in cfg.get("model", []):
            if isinstance(m, dict) and m.get("name") == target_model:
                provider_name = str(m.get("provider", ""))
                break

        if not provider_name:
            raise _http_error(
                400,
                f"Không tìm thấy cấu hình cho model '{target_model}'.",
                code="er_model_missing",
                params={"model": target_model},
            )

        raw_api_key = ""
        for p in cfg.get("provider", []):
            if isinstance(p, dict) and p.get("name") == provider_name:
                raw_api_key = str(p.get("api_key", "") or "")
                break

        if not raw_api_key.strip():
            raise _http_error(409, "Chưa nhập khóa API.", code="qa_no_key")

        secrets = _collect_all_secrets(cfg)
        try:
            result = ai_gateway.check_connection(
                cfg,
                transport=request.app.state.ai_transport,
                model=req_model or None,
            )
        except ai_gateway.AIGatewayError as err:
            raise _http_error(
                502,
                _scrub_all(str(err), secrets),
                code="cd_test_fail",
                params={"name": provider_name or "nhà cung cấp AI"},
                error_kind=err.error_kind,
            ) from err

        return {
            "model": result.model,
            "text": _scrub_all(result.text or "", secrets)[:200],
            "elapsed_ms": result.elapsed_ms,
        }

    # Có giá trị nháp: dựng cấu hình tạm trong bộ nhớ, KHÔNG ghi file.
    saved_cfg = _safe_load_config(config_path)
    saved_prov = _find_saved_provider(saved_cfg, req_name)
    base_url = req_url or (str(saved_prov.get("base_url", "")) if saved_prov else "")
    api_key = req_key if req_key != "" else (str(saved_prov.get("api_key", "") or "").strip() if saved_prov else "")
    prov_name = req_name or "temp_provider"
    secrets = _collect_all_secrets(saved_cfg, req_key)

    if not base_url or not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise _http_error(
            400,
            "Địa chỉ nhà cung cấp phải bắt đầu bằng http:// hoặc https://.",
            code="cd_url_invalid",
        )
    if not api_key.strip():
        raise _http_error(409, "Chưa nhập khóa API.", code="qa_no_key")

    # Chọn model theo thứ tự: model gửi lên -> chat_model mặc định nếu thuộc nhà cung cấp này -> model đầu tiên của nhà cung cấp này
    chosen_model = req_model
    if not chosen_model and isinstance(saved_cfg, dict):
        saved_models = [
            m
            for m in saved_cfg.get("model", [])
            if isinstance(m, dict) and m.get("provider") == req_name and m.get("name")
        ]
        default_chat = str(saved_cfg.get("defaults", {}).get("chat_model", "") or "")
        if any(m.get("name") == default_chat for m in saved_models):
            chosen_model = default_chat
        elif saved_models:
            chosen_model = str(saved_models[0]["name"])

    if not chosen_model:
        started = time.perf_counter()
        try:
            ai_gateway.list_models(
                base_url=base_url,
                api_key=api_key,
                transport=request.app.state.ai_transport,
            )
        except ai_gateway.AIGatewayError as err:
            raise _http_error(
                502,
                _scrub_all(str(err), secrets),
                code="cd_test_fail",
                params={"name": req_name or "nhà cung cấp AI"},
                error_kind=err.error_kind,
            ) from err
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return {
            "model": "",
            "text": "",
            "elapsed_ms": elapsed_ms,
        }

    temp_cfg = {
        "connection": {
            "first_token_timeout_s": 20,
            "stream_gap_timeout_s": 20,
            "retry_count": 0,
        },
        "defaults": {
            "chat_model": chosen_model,
            "embedding_model": "",
        },
        "provider": [
            {
                "name": prov_name,
                "kind": "openai_compatible",
                "base_url": base_url,
                "api_key": api_key,
            }
        ],
        "model": [
            {
                "name": chosen_model,
                "provider": prov_name,
                "max_output_tokens": 8192,
            }
        ],
    }

    try:
        result = ai_gateway.check_connection(
            temp_cfg,
            transport=request.app.state.ai_transport,
            model=chosen_model,
        )
    except ai_gateway.AIGatewayError as err:
        raise _http_error(
            502,
            _scrub_all(str(err), secrets),
            code="cd_test_fail",
            params={"name": req_name or "nhà cung cấp AI"},
            error_kind=err.error_kind,
        ) from err

    return {
        "model": result.model,
        "text": _scrub_all(result.text or "", secrets)[:200],
        "elapsed_ms": result.elapsed_ms,
    }
