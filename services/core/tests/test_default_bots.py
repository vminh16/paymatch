from core.persistence.default_bots import PLUGINS_DIR, SYSTEM_BOTS


def test_seeded_skills_are_the_plugin_files() -> None:
    for bot in SYSTEM_BOTS:
        assert bot["skill"]["content_md"] == (PLUGINS_DIR / bot["bot_id"] / "skill.md").read_text(encoding="utf-8")
