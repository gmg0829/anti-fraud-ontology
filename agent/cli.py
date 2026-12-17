"""python -m agent.cli "问题" [--role analyst|strategy_team] [--no-ontology]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.assistant import Assistant  # noqa: E402


def main(argv):
    role = argv[argv.index("--role") + 1] if "--role" in argv else "analyst"
    qs = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--role")]
    bot = Assistant(use_ontology="--no-ontology" not in argv)
    for q in qs:
        print(f"Q[{role}]: {q}")
        print(bot.answer(q, role).render())
        print()


if __name__ == "__main__":
    main(sys.argv[1:])
