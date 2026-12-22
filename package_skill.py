"""Build the standalone skill from the files used by the marketplace plugin."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
SKILL = ROOT / "skills" / "tracer"
ARCHIVE = ROOT / "packages" / "tracer.zip"
FILES = (
    "LICENSE",
    "SKILL.md",
    "agents/openai.yaml",
    "assets/report.html",
    "references/methodology-reviewer.md",
    "references/purpose-reviewer.md",
    "references/review.md",
    "references/reviewer.md",
    "scripts/graph.py",
    "scripts/report.py",
    "scripts/reviews.py",
    "scripts/tailnet.py",
    "scripts/tracer",
)


def build(target):
    """Include just the skill. Preserve CLI permissions and stable timestamps."""
    contents = {}
    for name in FILES:
        path = SKILL / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected a regular file inside the skill at {name}")
        contents[name] = path.read_bytes()
    if contents["LICENSE"] != (ROOT / "LICENSE").read_bytes():
        raise ValueError("Skill and repository licenses differ")
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w") as archive:
        for name, data in contents.items():
            entry = ZipInfo(f"tracer/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            mode = 0o100755 if name == "scripts/tracer" else 0o100644
            entry.external_attr = mode << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise OSError("Archive verification failed")


if __name__ == "__main__":
    build(ARCHIVE)
    print(ARCHIVE)
