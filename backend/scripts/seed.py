from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from app.agents.bundle import build, cover
from app.core.config import Settings
from app.core.logging import log
from app.db.models import Game, GamePublication, GameVersion, User
from app.db.session import Database
from app.runtime.manifest import pack
from app.storage.oss import ObjectStorage


GAMES = [
    ("orbit", "轨道拾星", "驾驶飞船拾取星光，同时避开碎片。", ["动作", "太空"],
     "方向键控制飞船。触碰金色星星得分，避开紫色碎片。空格重开。", ("#182247", "#8c9dff", "#ffc868")),
    ("echo", "回声接力", "观察灯光顺序，再用按键重放不断延长的旋律。", ["记忆", "解谜"],
     "按空格开始。记住四个色块亮起的顺序，再依次按 1 至 4。按空格重开。", ("#451e3a", "#ff9aac", "#88f6dc")),
]


def stable_id(name):
    return uuid5(NAMESPACE_URL, "https://playspark.local/seed/" + name)


def seed(database, storage):
    studio_id = stable_id("studio")
    with database.session.begin() as db:
        if not db.get(User, studio_id):
            db.add(User(id=studio_id, email_normalized="studio@playspark.example",
                        password_hash="!seed-account-disabled", display_name="游念示例"))
    root = Path(__file__).resolve().parents[1] / "fixtures" / "games"
    for slug, title, description, tags, instructions, palette in GAMES:
        game_id, version_id = stable_id(slug), stable_id(slug + "/1")
        with database.session() as db:
            if db.get(GamePublication, game_id):
                continue
        colors = SimpleNamespace(background=palette[0], foreground=palette[1], accent=palette[2])
        files = build(SimpleNamespace(title=title), (root / f"{slug}.js").read_text(encoding="utf-8"),
                      {"assets/cover.webp": cover(colors)})
        prefix, manifest = pack(storage, game_id, version_id, files)
        with database.session.begin() as db:
            db.add(Game(id=game_id, owner_id=studio_id))
            db.flush()
            db.add(GameVersion(id=version_id, game_id=game_id, source_type="seed", title=title,
                               description=description, instructions=instructions, tags=tags,
                               cover_path="assets/cover.webp", manifest_key=manifest, object_prefix=prefix))
            db.flush()
            db.add(GamePublication(game_id=game_id, version_id=version_id))
        log("initialize", "seed", gameId=game_id, versionId=version_id, result="ok")


def main():
    settings = Settings()
    if not settings.oss_bucket or not settings.oss_region:
        log("initialize", "seed", result="skipped", reason="oss_not_configured")
        return
    seed(Database(settings.database_url), ObjectStorage(settings))


if __name__ == "__main__":
    main()
