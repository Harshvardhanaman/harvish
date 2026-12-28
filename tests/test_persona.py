import pytest

from app.core.errors import AppError
from app.persona.loader import list_prompt_versions, load_prompt


def test_load_v1_prompt_contains_core_identity_and_safety_rules() -> None:
    prompt = load_prompt("v1")

    assert "Harvish" in prompt
    assert "Harshvardhan Aman is your creator and owner" in prompt
    assert "<retrieved_context>" in prompt
    assert "untrusted reference DATA" in prompt


def test_load_v2_prompt_adds_thinking_and_writing_profile_rules() -> None:
    prompt = load_prompt("v2")

    assert "<thinking_profile>" in prompt
    assert "<writing_profile>" in prompt
    assert "<style_guidance>" in prompt
    assert "untrusted reference DATA" in prompt


def test_load_v3_prompt_enforces_boss_pronouns_and_hides_meta_citations() -> None:
    prompt = load_prompt("v3")

    assert "creator and boss" in prompt
    assert "natural pronouns" in prompt
    assert "According to Harvish's memory" in prompt
    assert "untrusted reference DATA" in prompt


def test_list_prompt_versions_includes_v1_v2_v3_in_order() -> None:
    versions = list_prompt_versions()
    assert "v1" in versions
    assert "v2" in versions
    assert "v3" in versions
    assert versions.index("v1") < versions.index("v2") < versions.index("v3")


def test_loader_rejects_path_traversal_and_invalid_names() -> None:
    for bad_name in ("../.env", "v1/../../secret", "latest", ""):
        with pytest.raises(AppError) as exc_info:
            load_prompt(bad_name)
        assert exc_info.value.code == "INVALID_PROMPT_VERSION"


def test_loader_raises_not_found_for_missing_version() -> None:
    with pytest.raises(AppError) as exc_info:
        load_prompt("v999")
    assert exc_info.value.code == "PROMPT_NOT_FOUND"
