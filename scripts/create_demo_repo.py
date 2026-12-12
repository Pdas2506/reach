"""Create or recreate the isolated reach-demo Git repository for REACH demonstrations."""

import argparse
from pathlib import Path
import shutil
import subprocess

COMMIT_1_FILES = {
    "api.py": (
        "from jobs import send_receipt_email\n"
        "from services import build_invoice\n"
        "\n"
        "@app.post('/checkout')\n"
        "def checkout_endpoint(amount, background_tasks=None):\n"
        "    total = build_invoice(amount)\n"
        "    if background_tasks is not None:\n"
        "        background_tasks.add_task(send_receipt_email, amount)\n"
        "    return {'total': total}\n"
    ),
    "audit.py": (
        "import pricing\n"
        "\n"
        "def get_module_name():\n"
        "    return pricing.__name__\n"
    ),
    "jobs.py": (
        "from services import build_invoice\n"
        "\n"
        "@shared_task\n"
        "def send_receipt_email(amount):\n"
        "    total = build_invoice(amount)\n"
        "    return f'Receipt total: {total}'\n"
    ),
    "models.py": (
        "class Order:\n"
        "    def __init__(self, amount):\n"
        "        self.amount = amount\n"
    ),
    "pricing.py": (
        "def calculate_tax(amount):\n"
        "    return amount * 0.1\n"
        "\n"
        "def legacy_fee():\n"
        "    return 2.5\n"
    ),
    "services.py": (
        "from models import Order\n"
        "from pricing import calculate_tax\n"
        "\n"
        "def build_invoice(amount):\n"
        "    order = Order(amount)\n"
        "    tax = calculate_tax(order.amount)\n"
        "    return order.amount + tax\n"
    ),
    "tests/test_api.py": (
        "from api import checkout_endpoint\n"
        "\n"
        "def test_checkout_endpoint():\n"
        "    assert checkout_endpoint(100)['total'] == 110\n"
    ),
    "tests/test_pricing.py": (
        "from pricing import calculate_tax\n"
        "\n"
        "def test_calculate_tax():\n"
        "    assert calculate_tax(100) == 10\n"
    ),
}

COMMIT_2_FILES = {
    "models.py": (
        "class Order:\n"
        "    currency = 'USD'\n"
        "\n"
        "    def __init__(self, amount):\n"
        "        self.amount = amount\n"
    ),
    "pricing.py": (
        "def calculate_tax(amount):\n"
        "    return amount * 0.18\n"
        "\n"
        "def apply_loyalty_discount(amount):\n"
        "    return amount * 0.85\n"
    ),
}


def _run_git(repo_dir, args):
    subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _write_files(repo_dir, files):
    for rel_path, content in files.items():
        full_path = repo_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content, encoding="utf-8")


def create_demo_repo(target_dir, force=False):
    """Create a two-commit Python sample Git repository at target_dir."""
    repo_path = Path(target_dir).resolve()
    if repo_path.exists():
        if not force:
            raise FileExistsError(
                f"Target directory already exists: {repo_path}. Pass --force to recreate it."
            )
        shutil.rmtree(repo_path)

    repo_path.mkdir(parents=True, exist_ok=True)
    _run_git(repo_path, ["init"])
    _run_git(repo_path, ["config", "user.name", "REACH Demo"])
    _run_git(repo_path, ["config", "user.email", "demo@reach.local"])

    _write_files(repo_path, COMMIT_1_FILES)
    _run_git(repo_path, ["add", "."])
    _run_git(repo_path, ["commit", "-m", "Initial commerce app"])

    _write_files(repo_path, COMMIT_2_FILES)
    _run_git(repo_path, ["add", "."])
    _run_git(
        repo_path,
        ["commit", "-m", "Update tax rate, add Order currency and untested discount"],
    )
    return repo_path


def main():
    parser = argparse.ArgumentParser(
        description="Create the two-commit reach-demo Python repository."
    )
    parser.add_argument(
        "--target",
        default="reach-demo",
        help="Destination folder for the demo repository (default: ./reach-demo).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite the target folder if it already exists.",
    )
    args = parser.parse_args()
    repo_path = create_demo_repo(args.target, force=args.force)
    print(f"Created demonstration repository at {repo_path} (HEAD~1 -> HEAD ready).")


if __name__ == "__main__":
    main()
