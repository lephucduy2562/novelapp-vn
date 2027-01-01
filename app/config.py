"""Module đọc, ghi và kiểm tra cấu hình cho NovelApp-VN."""

import copy
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import tomllib
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PROVIDER_NAME_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
_CONFIG_LOCK = threading.Lock()
_MIN_MAX_OUTPUT_TOKENS = 256
_MAX_MAX_OUTPUT_TOKENS = 65536


class ConfigMissingError(Exception):
    """Ném ra khi file cấu hình không tồn tại."""
    pass


class ConfigError(Exception):
    """Ném ra khi nội dung file cấu hình thiếu ô bắt buộc hoặc không hợp lệ."""
    pass


def _default_config_path() -> Path:
    return _REPO_ROOT / "data" / "config.toml"


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Đọc cấu hình từ file TOML và trả về dưới dạng dict.

    Tham số:
        path: Đường dẫn file cấu hình TOML. Mặc định là 'data/config.toml'
              tính từ thư mục gốc của repo (_REPO_ROOT).

    Trả về:
        dict chứa dữ liệu cấu hình đã được phân tích và kiểm tra tính hợp lệ.

    Ngoại lệ:
        ConfigMissingError: Khi file cấu hình không tồn tại.
        ConfigError: Khi thiếu ô bắt buộc hoặc cấu hình không hợp lệ.
    """
    if path is None:
        config_file = _default_config_path()
    else:
        config_file = Path(path)

    if not config_file.is_file():
        from app.api import _tag_error

        raise _tag_error(ConfigMissingError("Chưa có cấu hình khóa"), "er_ai_not_set")

    from app.api import _tag_error

    try:
        with open(config_file, "rb") as f:
            data = tomllib.load(f)
    except Exception as e:
        raise _tag_error(ConfigError(f"Lỗi khi đọc file cấu hình: {e}"), "cd_config_broken") from e

    # 1. Kiểm tra phần connection
    if "connection" not in data or not isinstance(data["connection"], dict):
        raise _tag_error(ConfigError("Thiếu phần cấu hình bắt buộc: [connection]"), "cd_config_broken")

    connection = data["connection"]
    required_keys = ("first_token_timeout_s", "stream_gap_timeout_s", "retry_count")
    for required_key in required_keys:
        if required_key not in connection:
            raise _tag_error(ConfigError(f"Thiếu ô bắt buộc trong [connection]: '{required_key}'"), "cd_config_broken")

    # 2. Kiểm tra phần defaults
    if "defaults" not in data or not isinstance(data["defaults"], dict):
        raise _tag_error(ConfigError("Thiếu phần cấu hình bắt buộc: [defaults]"), "cd_config_broken")

    defaults = data["defaults"]
    if "chat_model" not in defaults or not defaults["chat_model"]:
        raise _tag_error(ConfigError("Thiếu ô bắt buộc trong [defaults]: 'chat_model' (hoặc để trống)"), "cd_config_broken")

    # 3. Kiểm tra danh sách provider
    if "provider" not in data or not isinstance(data["provider"], list) or len(data["provider"]) == 0:
        raise _tag_error(ConfigError("Thiếu cấu hình bắt buộc: phải có ít nhất một [[provider]]"), "cd_config_broken")

    provider_names: set[str] = set()
    provider_keys = ("name", "base_url")
    for idx, provider in enumerate(data["provider"]):
        if not isinstance(provider, dict):
            raise _tag_error(ConfigError(f"[[provider]] thứ {idx + 1} phải là một bảng dữ liệu"), "cd_config_broken")
        for provider_key in provider_keys:
            if not provider.get(provider_key):
                raise _tag_error(ConfigError(f"Thiếu ô bắt buộc '{provider_key}' trong [[provider]] thứ {idx + 1}"), "cd_config_broken")
        provider_names.add(provider["name"])

    # 4. Kiểm tra danh sách model
    if "model" not in data or not isinstance(data["model"], list) or len(data["model"]) == 0:
        raise _tag_error(ConfigError("Thiếu cấu hình bắt buộc: phải có ít nhất một [[model]]"), "cd_config_broken")

    model_names: set[str] = set()
    model_keys = ("name", "provider")
    for idx, m in enumerate(data["model"]):
        if not isinstance(m, dict):
            raise _tag_error(ConfigError(f"[[model]] thứ {idx + 1} phải là một bảng dữ liệu"), "cd_config_broken")
        for model_key in model_keys:
            if not m.get(model_key):
                raise _tag_error(ConfigError(f"Thiếu ô bắt buộc '{model_key}' trong [[model]] thứ {idx + 1}"), "cd_config_broken")
        if m["provider"] not in provider_names:
            raise _tag_error(ConfigError(f"Model '{m['name']}' trỏ tới nhà cung cấp không tồn tại: '{m['provider']}'"), "cd_config_broken")
        if "max_output_tokens" not in m:
            raise _tag_error(
                ConfigError(f"Thiếu ô bắt buộc 'max_output_tokens' trong [[model]] '{m['name']}'"),
                "cd_config_broken",
            )
        mot = m["max_output_tokens"]
        if isinstance(mot, bool) or not isinstance(mot, int) or mot <= 0:
            raise _tag_error(
                ConfigError(f"Ô 'max_output_tokens' của model '{m['name']}' phải là số nguyên dương."),
                "cd_config_broken",
            )
        if "context_window_tokens" in m:
            cw = m["context_window_tokens"]
            if isinstance(cw, bool) or not isinstance(cw, int) or cw <= 0:
                raise _tag_error(
                    ConfigError(f"Ô 'context_window_tokens' của model '{m['name']}' phải là số nguyên dương."),
                    "cd_config_broken",
                )
        model_names.add(m["name"])

    # 5. Kiểm tra tính hợp lệ của chat_model và embedding_model (bỏ qua fallback_model cũ nếu còn)
    chat_model = defaults["chat_model"]
    if chat_model not in model_names:
        raise _tag_error(ConfigError(f"Ô 'defaults.chat_model' trỏ tới model không tồn tại: '{chat_model}'"), "cd_config_broken")

    embedding_model = defaults.get("embedding_model")
    if embedding_model and embedding_model not in model_names:
        raise _tag_error(ConfigError(f"Ô 'defaults.embedding_model' trỏ tới model không tồn tại: '{embedding_model}'"), "cd_config_broken")

    if "role_models" in defaults:
        role_models = defaults["role_models"]
        if not isinstance(role_models, dict):
            raise _tag_error(ConfigError("Mục [defaults.role_models] phải là một bảng dữ liệu."), "cd_config_broken")
        from app.preset import VALID_WRITING_STEP_ROLES

        for role, role_model in role_models.items():
            if role not in VALID_WRITING_STEP_ROLES:
                raise _tag_error(ConfigError(f"Vai không hợp lệ trong [defaults.role_models]: '{role}'"), "cd_config_broken")
            if not isinstance(role_model, str) or not role_model.strip() or role_model not in model_names:
                raise _tag_error(
                    ConfigError(f"Ô 'defaults.role_models.{role}' trỏ tới model không tồn tại: '{role_model}'"),
                    "cd_config_broken",
                )

    if "logging" in data:
        logging_cfg = data["logging"]
        if not isinstance(logging_cfg, dict):
            raise _tag_error(ConfigError("Mục [logging] phải là một bảng dữ liệu."), "cd_config_broken")
        if "ai_call_log_enabled" in logging_cfg:
            if not isinstance(logging_cfg["ai_call_log_enabled"], bool):
                raise _tag_error(ConfigError("Ô 'logging.ai_call_log_enabled' phải là đúng hoặc sai."), "cd_config_broken")

    return data


def _format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    from app.api import _tag_error

    raise _tag_error(
        ConfigError(f"Kiểu dữ liệu không được hỗ trợ khi ghi TOML: {type(val).__name__}"),
        "cd_config_save_failed",
    )


def _serialize_toml(config: dict[str, Any]) -> str:
    if not isinstance(config, dict):
        from app.api import _tag_error

        raise _tag_error(ConfigError("Cấu hình phải là một dict."), "cd_config_save_failed")

    lines: list[str] = []

    # Ghi các giá trị đơn ở gốc nếu có
    for k, v in config.items():
        if not isinstance(v, (dict, list)):
            lines.append(f"{k} = {_format_toml_value(v)}")
    if lines:
        lines.append("")

    # Thứ tự ưu tiên các bảng đơn
    preferred_tables = ("connection", "defaults", "logging", "lexicon")
    table_keys = [k for k in preferred_tables if k in config and isinstance(config[k], dict)]
    for k, v in config.items():
        if isinstance(v, dict) and k not in table_keys:
            table_keys.append(k)

    for t_key in table_keys:
        table_dict = config[t_key]
        lines.append(f"[{t_key}]")
        sub_tables: list[tuple[str, dict[str, Any]]] = []
        for k, v in table_dict.items():
            if isinstance(v, dict):
                sub_tables.append((k, v))
            else:
                lines.append(f"{k} = {_format_toml_value(v)}")
        lines.append("")
        for sub_key, sub_dict in sub_tables:
            lines.append(f"[{t_key}.{sub_key}]")
            for k, v in sub_dict.items():
                lines.append(f"{k} = {_format_toml_value(v)}")
            lines.append("")

    # Thứ tự ưu tiên các mảng bảng
    preferred_arrays = ("provider", "model")
    array_keys = [k for k in preferred_arrays if k in config and isinstance(config[k], list)]
    for k, v in config.items():
        if isinstance(v, list) and k not in array_keys:
            array_keys.append(k)

    for a_key in array_keys:
        arr = config[a_key]
        for item in arr:
            if not isinstance(item, dict):
                from app.api import _tag_error

                raise _tag_error(
                    ConfigError(f"Phần tử trong [[{a_key}]] phải là một bảng dữ liệu."),
                    "cd_config_broken",
                )
            lines.append(f"[[{a_key}]]")
            for k, v in item.items():
                lines.append(f"{k} = {_format_toml_value(v)}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def save_config(config: dict[str, Any], path: str | Path | None = None) -> None:
    """Ghi cấu hình ra file TOML một cách an toàn (qua file tạm và kiểm tra lại bằng load_config)."""
    target_path = _default_config_path() if path is None else Path(path)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    toml_text = _serialize_toml(config)

    fd, tmp_name = tempfile.mkstemp(
        prefix=".config_tmp_",
        suffix=".toml",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(toml_text)
        # Kiểm tra tính hợp lệ trước khi thay thế file thật
        load_config(tmp_path)
        os.replace(str(tmp_path), str(target_path))
    except Exception as err:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        if isinstance(err, ConfigError):
            raise
        from app.api import _tag_error

        raise _tag_error(ConfigError(f"Cấu hình không hợp lệ khi lưu: {err}"), "cd_config_save_failed") from err


def mask_api_key(api_key: str | None) -> str:
    """Che khóa API: rỗng -> '', dài >= 8 -> '••••' + 4 ký tự cuối, ngắn hơn -> '••••'."""
    api_key = (api_key or "").strip()
    if not api_key:
        return ""
    if len(api_key) >= 8:
        return "••••" + api_key[-4:]
    return "••••"


def _validate_provider_name(name: Any) -> str:
    from app.api import _tag_error

    if not isinstance(name, str) or not _PROVIDER_NAME_RE.match(name):
        raise _tag_error(
            ValueError(
                "Tên nhà cung cấp không hợp lệ (chỉ dùng chữ thường a-z, số 0-9, dấu gạch ngang/dưới, dài 1–40 ký tự)."
            ),
            "cd_provider_name_invalid",
        )
    return name


def _validate_base_url(base_url: Any) -> str:
    from app.api import _tag_error

    if not isinstance(base_url, str) or not (
        base_url.startswith("http://") or base_url.startswith("https://")
    ):
        raise _tag_error(
            ValueError("Địa chỉ nhà cung cấp phải bắt đầu bằng http:// hoặc https://."),
            "cd_url_invalid",
        )
    return base_url


def _validate_model_name(name: Any) -> str:
    from app.api import _tag_error

    if not isinstance(name, str) or not name.strip():
        raise _tag_error(ValueError("Tên model chat không được để trống."), "cd_model_name_empty")
    return name.strip()


def _validate_max_output_tokens(max_output_tokens: Any) -> int:
    from app.api import _tag_error

    if (
        isinstance(max_output_tokens, bool)
        or not isinstance(max_output_tokens, int)
        or not (_MIN_MAX_OUTPUT_TOKENS <= max_output_tokens <= _MAX_MAX_OUTPUT_TOKENS)
    ):
        raise _tag_error(
            ValueError("Số chữ ra tối đa phải là số nguyên từ 256 đến 65.536."),
            "cd_max_tokens_range",
        )
    return max_output_tokens


def _ensure_config_skeleton(config: dict[str, Any] | None, chat_model: str = "") -> dict[str, Any]:
    if config is None:
        return {
            "connection": {
                "first_token_timeout_s": 120,
                "stream_gap_timeout_s": 60,
                "retry_count": 1,
            },
            "defaults": {
                "chat_model": chat_model,
                "embedding_model": "",
            },
            "provider": [],
            "model": [],
        }
    new_cfg = copy.deepcopy(config)
    if "connection" not in new_cfg or not isinstance(new_cfg["connection"], dict):
        new_cfg["connection"] = {
            "first_token_timeout_s": 120,
            "stream_gap_timeout_s": 60,
            "retry_count": 1,
        }
    if "defaults" not in new_cfg or not isinstance(new_cfg["defaults"], dict):
        new_cfg["defaults"] = {
            "chat_model": chat_model,
            "embedding_model": "",
        }
    if "provider" not in new_cfg or not isinstance(new_cfg["provider"], list):
        new_cfg["provider"] = []
    if "model" not in new_cfg or not isinstance(new_cfg["model"], list):
        new_cfg["model"] = []
    return new_cfg


def add_provider(
    config: dict[str, Any] | None,
    *,
    name: str,
    base_url: str,
    api_key: str = "",
) -> dict[str, Any]:
    """Thêm nhà cung cấp AI mới vào bản sao cấu hình."""
    from app.api import _tag_error

    valid_name = _validate_provider_name(name)
    valid_url = _validate_base_url(base_url)
    new_cfg = _ensure_config_skeleton(config)
    for p in new_cfg["provider"]:
        if isinstance(p, dict) and p.get("name") == valid_name:
            raise _tag_error(
                ValueError(f"Đã có nhà cung cấp tên {valid_name}."),
                "cd_provider_dup",
                {"name": valid_name},
            )
    new_cfg["provider"].append(
        {
            "name": valid_name,
            "kind": "openai_compatible",
            "base_url": valid_url,
            "api_key": api_key.strip() if isinstance(api_key, str) else "",
        }
    )
    return new_cfg


def edit_provider(
    config: dict[str, Any],
    *,
    name: str,
    base_url: str | None = None,
    api_key: str = "",
    new_name: str | None = None,
) -> dict[str, Any]:
    """Sửa thông tin nhà cung cấp AI; api_key rỗng là giữ khóa cũ; đổi tên thì đổi theo ở model."""
    from app.api import _tag_error

    new_cfg = copy.deepcopy(config)
    providers = new_cfg.setdefault("provider", [])
    target = None
    for p in providers:
        if isinstance(p, dict) and p.get("name") == name:
            target = p
            break
    if target is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhà cung cấp '{name}'."),
            "er_not_found",
            {"thing": "nhà cung cấp này"},
        )

    final_name = name
    if new_name is not None and new_name != "" and new_name != name:
        final_name = _validate_provider_name(new_name)
        for p in providers:
            if isinstance(p, dict) and p is not target and p.get("name") == final_name:
                raise _tag_error(
                    ValueError(f"Đã có nhà cung cấp tên {final_name}."),
                    "cd_provider_dup",
                    {"name": final_name},
                )

    if base_url is not None:
        target["base_url"] = _validate_base_url(base_url)

    target["kind"] = target.get("kind") or "openai_compatible"
    if isinstance(api_key, str) and api_key.strip():
        target["api_key"] = api_key.strip()
    elif "api_key" not in target:
        target["api_key"] = ""

    if final_name != name:
        target["name"] = final_name
        for m in new_cfg.get("model", []):
            if isinstance(m, dict) and m.get("provider") == name:
                m["provider"] = final_name

    return new_cfg


def remove_provider(
    config: dict[str, Any],
    *,
    name: str,
) -> dict[str, Any]:
    """Xóa nhà cung cấp AI nếu không còn model nào dùng và cấu hình còn nhà cung cấp khác."""
    from app.api import _tag_error

    new_cfg = copy.deepcopy(config)
    providers = new_cfg.get("provider", [])
    idx = -1
    for i, p in enumerate(providers):
        if isinstance(p, dict) and p.get("name") == name:
            idx = i
            break
    if idx < 0:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhà cung cấp '{name}'."),
            "er_not_found",
            {"thing": "nhà cung cấp này"},
        )

    model_count = sum(
        1
        for m in new_cfg.get("model", [])
        if isinstance(m, dict) and m.get("provider") == name
    )
    if model_count > 0:
        raise _tag_error(
            ValueError(f"{model_count} model đang dùng nhà cung cấp này."),
            "cd_provider_in_use",
            {"k": model_count},
        )
    if len(providers) <= 1:
        raise _tag_error(
            ValueError("Phải giữ ít nhất một nhà cung cấp trong tệp cấu hình."),
            "cd_provider_in_use",
            {"k": 0},
        )
    providers.pop(idx)
    return new_cfg


def add_model(
    config: dict[str, Any],
    *,
    name: str,
    provider: str,
    max_output_tokens: int = 8192,
) -> dict[str, Any]:
    """Thêm model AI mới vào bản sao cấu hình."""
    from app.api import _tag_error

    valid_name = _validate_model_name(name)
    valid_tokens = _validate_max_output_tokens(max_output_tokens)
    new_cfg = copy.deepcopy(config)
    provider_names = {
        p.get("name") for p in new_cfg.get("provider", []) if isinstance(p, dict)
    }
    if provider not in provider_names:
        raise _tag_error(
            ValueError(f"Không tìm thấy nhà cung cấp '{provider}'."),
            "er_model_missing",
            {"model": provider},
        )
    for m in new_cfg.setdefault("model", []):
        if isinstance(m, dict) and m.get("name") == valid_name:
            raise _tag_error(
                ValueError(f"Model {valid_name} đã có trong danh sách."),
                "cd_model_dup",
                {"model": valid_name},
            )
    new_cfg["model"].append(
        {
            "name": valid_name,
            "provider": provider,
            "max_output_tokens": valid_tokens,
        }
    )
    return new_cfg


def edit_model(
    config: dict[str, Any],
    *,
    name: str,
    provider: str,
    max_output_tokens: int,
) -> dict[str, Any]:
    """Sửa nhà cung cấp và số chữ ra tối đa của model; giữ nguyên tên và các trường khác."""
    from app.api import _tag_error

    valid_tokens = _validate_max_output_tokens(max_output_tokens)
    new_cfg = copy.deepcopy(config)
    provider_names = {
        p.get("name") for p in new_cfg.get("provider", []) if isinstance(p, dict)
    }
    if provider not in provider_names:
        raise _tag_error(
            ValueError(f"Không tìm thấy nhà cung cấp '{provider}'."),
            "er_model_missing",
            {"model": provider},
        )
    target = None
    for m in new_cfg.get("model", []):
        if isinstance(m, dict) and m.get("name") == name:
            target = m
            break
    if target is None:
        raise _tag_error(
            ValueError(f"Không tìm thấy model '{name}'."),
            "er_model_missing",
            {"model": name},
        )
    target["provider"] = provider
    target["max_output_tokens"] = valid_tokens
    return new_cfg


def remove_model(
    config: dict[str, Any],
    *,
    name: str,
    used_by: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Xóa model nếu không phải mặc định, không là embedding_model, không nằm trong role_models và không có vai dùng."""
    from app.api import _tag_error

    new_cfg = copy.deepcopy(config)
    models = new_cfg.get("model", [])
    idx = -1
    for i, m in enumerate(models):
        if isinstance(m, dict) and m.get("name") == name:
            idx = i
            break
    if idx < 0:
        raise _tag_error(
            ValueError(f"Không tìm thấy model '{name}'."),
            "er_model_missing",
            {"model": name},
        )
    defaults = new_cfg.get("defaults", {})
    default_chat = str(defaults.get("chat_model", "") or "")
    default_emb = str(defaults.get("embedding_model", "") or "")
    default_roles = defaults.get("role_models") if isinstance(defaults.get("role_models"), dict) else {}
    in_default_roles = any(v == name for v in default_roles.values())

    if name == default_chat or name == default_emb or in_default_roles or (used_by and len(used_by) > 0):
        raise _tag_error(
            ValueError("Đang có vai dùng model này."),
            "cd_model_in_use",
            {"model": name},
        )
    models.pop(idx)
    return new_cfg


def set_default_model(
    config: dict[str, Any],
    *,
    name: str,
) -> dict[str, Any]:
    """Đổi model mặc định (defaults.chat_model) sang một model đã có."""
    from app.api import _tag_error

    new_cfg = copy.deepcopy(config)
    model_names = {
        m.get("name") for m in new_cfg.get("model", []) if isinstance(m, dict)
    }
    if name not in model_names:
        raise _tag_error(
            ValueError(f"Không tìm thấy model '{name}'."),
            "er_model_missing",
            {"model": name},
        )
    new_cfg.setdefault("defaults", {})["chat_model"] = name
    return new_cfg


def set_chat_provider(
    config: dict[str, Any] | None,
    name: str,
    base_url: str,
    api_key: str,
    chat_model: str,
    max_output_tokens: int = 8192,
) -> dict[str, Any]:
    """Tạo hoặc cập nhật nhà cung cấp và model chat mặc định, trả về bản sao cấu hình mới."""
    valid_name = _validate_provider_name(name)
    valid_url = _validate_base_url(base_url)
    valid_model = _validate_model_name(chat_model)
    valid_tokens = _validate_max_output_tokens(max_output_tokens)

    new_cfg = _ensure_config_skeleton(config, chat_model=valid_model)
    new_cfg["defaults"]["chat_model"] = valid_model
    name = valid_name
    base_url = valid_url
    chat_model = valid_model
    max_output_tokens = valid_tokens
    api_key = api_key.strip()

    # Cập nhật hoặc thêm [[provider]]
    found_provider = False
    for p in new_cfg["provider"]:
        if isinstance(p, dict) and p.get("name") == name:
            p["kind"] = "openai_compatible"
            p["base_url"] = base_url
            if api_key != "":
                p["api_key"] = api_key
            elif "api_key" not in p:
                p["api_key"] = ""
            found_provider = True
            break

    if not found_provider:
        new_cfg["provider"].append(
            {
                "name": name,
                "kind": "openai_compatible",
                "base_url": base_url,
                "api_key": api_key if api_key != "" else "",
            }
        )

    # Cập nhật hoặc thêm [[model]]
    found_model = False
    for m in new_cfg["model"]:
        if isinstance(m, dict) and m.get("name") == chat_model:
            m["provider"] = name
            m["max_output_tokens"] = max_output_tokens
            found_model = True
            break

    if not found_model:
        new_cfg["model"].append(
            {
                "name": chat_model,
                "provider": name,
                "max_output_tokens": max_output_tokens,
            }
        )

    new_cfg["defaults"]["chat_model"] = chat_model
    return new_cfg
