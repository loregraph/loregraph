import re
from pathlib import Path

ROOT = Path(__file__).parents[1]


def tokens(path: Path) -> dict[str, dict[str, str]]:
    dark, light = re.findall(r":root\s*\{([^}]*)\}", path.read_text())
    declarations = re.compile(r"(--[\w-]+):\s*([^;]+);")
    return {
        theme: {
            name: " ".join(value.split()) for name, value in declarations.findall(css)
        }
        for theme, css in (("dark", dark), ("light", light))
    }


def test_server_pages_use_the_explorer_tokens():
    explorer = tokens(ROOT / "web/explorer/src/styles/tokens.css")
    pages = tokens(ROOT / "src/loregraph/pages/style.css")
    for theme, values in pages.items():
        assert values, theme
        assert values == {name: explorer[theme].get(name) for name in values}, theme
