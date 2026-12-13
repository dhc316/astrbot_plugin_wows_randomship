"""Generate documentation previews from the same local renderer as the bot."""

import ast
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wows.cards import Cards  # noqa: E402


def main():
    destination = ROOT / "docs/screenshots"
    destination.mkdir(parents=True, exist_ok=True)
    help_lines = next(
        ast.literal_eval(node.value)
        for node in ast.parse((ROOT / "main.py").read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "HELP"
            for target in node.targets
        )
    )
    with tempfile.TemporaryDirectory() as directory:
        renderer = Cards(
            Path(directory), Path(directory) / "font.ttf", ROOT / "logo.png"
        )
        previews = {
            "result-card.png": renderer.render_ship(
                {
                    "name": "得梅因",
                    "name_en": "Des Moines",
                    "tier": 10,
                    "type": "Cruiser",
                    "nation": "usa",
                },
                "完整港口",
                "10级 / 美国 / 巡洋舰",
                12,
                True,
            ),
            "help-card.png": renderer.render(
                "随机战舰使用指南", "选好条件，让下一次出航多一点随机。", help_lines
            ),
            "status-card.png": renderer.render(
                "账号状态",
                "港口已就绪，随时出航",
                [
                    "账号：演示舰长 · 亚服",
                    "当前船池：完整港口",
                    "舰船数量：128 艘",
                    "更新港口 → 刷新公开船池",
                    "登录 → 重新授权完整港口，支持重复验证",
                ],
            ),
        }
        for name, source in previews.items():
            shutil.copyfile(source, destination / name)
            print(destination / name)


if __name__ == "__main__":
    main()
