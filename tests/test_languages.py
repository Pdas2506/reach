"""Tests for multi-language detection, Tree-sitter adapters, and universal file diffs."""

import subprocess

from fastapi.testclient import TestClient

from reach.api import create_app
from reach.impact import analyze_impact
from reach.languages import (
    analyze_source_for_file,
    detect_repository_languages,
)
from reach.report import generate_markdown_report, generate_review_comment


def _git(repo_dir, *args):
    subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_git_repo(repo_dir):
    _git(repo_dir, "init")
    _git(repo_dir, "config", "user.name", "REACH Test")
    _git(repo_dir, "config", "user.email", "reach-test@example.com")


def _commit_files(repo_dir, files, message):
    for rel_path, content in files.items():
        target = repo_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", message)


def test_detect_repository_languages_classifies_ast_and_file_diff_tiers():
    summary = detect_repository_languages([
        "app.py",
        "src/utils.js",
        "src/Button.jsx",
        "src/types.ts",
        "src/Page.tsx",
        "src/main/java/com/acme/OrderController.java",
        "README.md",
        ".github/workflows/ci.yml",
        "assets/logo.svg",
        "assets/banner.webp",
    ])

    assert summary["total_files"] == 10
    assert summary["supported_languages"] == [
        "JSX",
        "Java",
        "JavaScript",
        "Python",
        "TSX",
        "TypeScript",
    ]
    assert set(summary["unsupported_languages"]) == {"Markdown", "SVG", "WebP", "YAML"}
    assert summary["file_counts_by_language"]["Python"] == 1
    assert summary["file_counts_by_language"]["SVG"] == 1
    by_lang = {entry["language"]: entry for entry in summary["detected_languages"]}
    assert by_lang["Java"]["analysis_mode"] == "ast_and_graph"
    assert by_lang["Markdown"]["analysis_mode"] == "file_diff_only"
    assert by_lang["Markdown"]["capabilities"] == ["file_diff"]


def test_javascript_and_jsx_cross_file_impact_routes_and_tests(tmp_path):
    repo_dir = tmp_path / "js_jsx_repo"
    repo_dir.mkdir()
    _init_git_repo(repo_dir)

    _commit_files(
        repo_dir,
        {
            "src/pricing.js": (
                "export function calculateTotal(price) {\n"
                "  return price * 1.1;\n"
                "}\n"
            ),
            "src/PriceBadge.jsx": (
                "import { calculateTotal } from './pricing';\n\n"
                "export function PriceBadge({ price }) {\n"
                "  return <span>{calculateTotal(price)}</span>;\n"
                "}\n"
            ),
            "src/CheckoutView.jsx": (
                "import { PriceBadge } from './PriceBadge';\n\n"
                "export function CheckoutView({ price }) {\n"
                "  return <div><PriceBadge price={price} /></div>;\n"
                "}\n"
            ),
            "src/server.js": (
                "import { calculateTotal } from './pricing';\n\n"
                "export function handleCheckout(req, res) {\n"
                "  return calculateTotal(req.body.price);\n"
                "}\n\n"
                "app.get('/checkout', handleCheckout);\n"
            ),
            "src/pricing.test.js": (
                "import { calculateTotal } from './pricing';\n\n"
                "test('computes total', () => {\n"
                "  calculateTotal(10);\n"
                "});\n"
            ),
        },
        "Initial JS and JSX app",
    )

    _commit_files(
        repo_dir,
        {
            "src/pricing.js": (
                "export function calculateTotal(price) {\n"
                "  return price * 1.2;\n"
                "}\n"
            ),
        },
        "Update tax rate in calculateTotal",
    )

    report = analyze_impact(repo_dir, "HEAD~1", "HEAD")
    assert report["changed_functions"]["modified"] == ["src/pricing.js::calculateTotal"]
    assert "src/PriceBadge.jsx::PriceBadge" in report["affected_application_functions"]["all"]
    assert "src/CheckoutView.jsx::CheckoutView" in report["affected_application_functions"]["indirect"]
    assert "src/server.js::handleCheckout" in report["affected_application_functions"]["all"]
    assert any(
        r["method"] == "GET" and r["path"] == "/checkout"
        for r in report["affected_routes"]
    )
    assert "src/pricing.test.js::test_computes_total" in report["related_tests"]
    assert "JavaScript" in report["language_summary"]["supported_languages"]
    assert "JSX" in report["language_summary"]["supported_languages"]


def test_typescript_and_tsx_interfaces_calls_and_tests(tmp_path):
    repo_dir = tmp_path / "ts_tsx_repo"
    repo_dir.mkdir()
    _init_git_repo(repo_dir)

    _commit_files(
        repo_dir,
        {
            "src/models.ts": (
                "export interface Invoice {\n"
                "  subtotal: number;\n"
                "}\n\n"
                "export const formatInvoice = (inv: Invoice): string => {\n"
                "  return String(inv.subtotal);\n"
                "};\n"
            ),
            "src/InvoiceCard.tsx": (
                "import { formatInvoice, Invoice } from './models';\n\n"
                "export function InvoiceCard(props: { invoice: Invoice }) {\n"
                "  return <div>{formatInvoice(props.invoice)}</div>;\n"
                "}\n"
            ),
            "src/models.spec.ts": (
                "import { formatInvoice } from './models';\n\n"
                "it('formats invoice', () => {\n"
                "  formatInvoice({ subtotal: 25 });\n"
                "});\n"
            ),
        },
        "Initial TS and TSX project",
    )

    _commit_files(
        repo_dir,
        {
            "src/models.ts": (
                "export interface Invoice {\n"
                "  subtotal: number;\n"
                "  currency: string;\n"
                "}\n\n"
                "export const formatInvoice = (inv: Invoice): string => {\n"
                "  return `${inv.currency} ${inv.subtotal}`;\n"
                "};\n"
            ),
        },
        "Add currency to Invoice and formatInvoice",
    )

    report = analyze_impact(repo_dir, "HEAD~1", "HEAD")
    assert report["changed_classes"]["modified"] == ["src/models.ts::Invoice"]
    assert report["changed_functions"]["modified"] == ["src/models.ts::formatInvoice"]
    assert "src/InvoiceCard.tsx::InvoiceCard" in report["affected_application_functions"]["all"]
    assert "src/models.spec.ts::test_formats_invoice" in report["related_tests"]
    assert set(report["language_summary"]["supported_languages"]) == {"TSX", "TypeScript"}


def test_java_packages_classes_spring_routes_and_junit_tests(tmp_path):
    repo_dir = tmp_path / "java_repo"
    repo_dir.mkdir()
    _init_git_repo(repo_dir)

    _commit_files(
        repo_dir,
        {
            "src/main/java/com/acme/TaxService.java": (
                "package com.acme;\n\n"
                "public class TaxService {\n"
                "    public double computeTax(double amount) {\n"
                "        return amount * 0.1;\n"
                "    }\n"
                "}\n"
            ),
            "src/main/java/com/acme/OrderController.java": (
                "package com.acme;\n\n"
                "import com.acme.TaxService;\n\n"
                "public class OrderController {\n"
                "    private final TaxService taxService = new TaxService();\n\n"
                "    @GetMapping(\"/orders/tax\")\n"
                "    public double getOrderTax(double amount) {\n"
                "        return taxService.computeTax(amount);\n"
                "    }\n"
                "}\n"
            ),
            "src/test/java/com/acme/OrderControllerTest.java": (
                "package com.acme;\n\n"
                "import com.acme.OrderController;\n\n"
                "public class OrderControllerTest {\n"
                "    @Test\n"
                "    public void verifiesOrderTax() {\n"
                "        OrderController ctrl = new OrderController();\n"
                "        ctrl.getOrderTax(100.0);\n"
                "    }\n"
                "}\n"
            ),
        },
        "Initial Java Spring service",
    )

    _commit_files(
        repo_dir,
        {
            "src/main/java/com/acme/TaxService.java": (
                "package com.acme;\n\n"
                "public class TaxService {\n"
                "    public double computeTax(double amount) {\n"
                "        return amount * 0.15;\n"
                "    }\n"
                "}\n"
            ),
        },
        "Update computeTax rate",
    )

    report = analyze_impact(repo_dir, "HEAD~1", "HEAD")
    assert "src/main/java/com/acme/TaxService.java::computeTax" in report["changed_functions"]["modified"]
    assert "src/main/java/com/acme/OrderController.java::getOrderTax" in report["affected_application_functions"]["all"]
    assert any(
        r["method"] == "GET" and r["path"] == "/orders/tax"
        for r in report["affected_routes"]
    )
    assert "src/test/java/com/acme/OrderControllerTest.java::verifiesOrderTax" in report["related_tests"]
    assert report["language_summary"]["supported_languages"] == ["Java"]


def test_universal_file_diff_handles_markdown_yaml_svg_and_binary_webp_repo(tmp_path):
    repo_dir = tmp_path / "docs_assets_repo"
    repo_dir.mkdir()
    _init_git_repo(repo_dir)

    _commit_files(
        repo_dir,
        {
            "README.md": "# Profile\nInitial bio\n",
            ".github/workflows/update.yml": "name: Profile Update\non: [push]\n",
            "assets/badge.svg": "<svg><text>v1</text></svg>\n",
            "assets/trust.webp": b"RIFF\x00\x00\x00\x00WEBPVP8 v1",
        },
        "Initial docs and assets",
    )

    _commit_files(
        repo_dir,
        {
            "README.md": "# Profile\nUpdated bio\nAdded links\n",
            "assets/trust.webp": b"RIFF\x01\x02\x03\x04WEBPVP8 v2-changed-bytes",
        },
        "Update README and binary WebP asset",
    )

    client = TestClient(create_app(allowed_roots=[tmp_path]))
    response = client.post(
        "/analyze",
        json={"repo_path": str(repo_dir), "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["changed_files"] == ["README.md", "assets/trust.webp"]
    details_by_path = {item["file_path"]: item for item in data["changed_file_details"]}
    assert details_by_path["README.md"]["language"] == "Markdown"
    assert details_by_path["README.md"]["analysis_mode"] == "file_diff_only"
    assert details_by_path["README.md"]["lines_added"] >= 2
    assert details_by_path["assets/trust.webp"]["language"] == "WebP"
    assert details_by_path["assets/trust.webp"]["analysis_mode"] == "file_diff_only"

    lang_summary = data["language_summary"]
    assert lang_summary["total_files"] == 4
    assert lang_summary["supported_languages"] == []
    assert set(lang_summary["unsupported_languages"]) == {"Markdown", "SVG", "WebP", "YAML"}
    assert any("universal file-level diff report generated" in w for w in data["warnings"])

    markdown = generate_markdown_report(data)
    assert "## Detected Languages & Capabilities" in markdown
    assert "## Changed File Details" in markdown
    assert "File-Level Diff Only" in markdown

    comment = generate_review_comment(data)
    assert "across 2 file(s)." in comment
    assert "**Languages:**" in comment


def test_language_adapter_rejects_null_bytes_safely():
    try:
        analyze_source_for_file("bad.js", "const a = 1;\x00")
        raised = False
    except ValueError:
        raised = True
    assert raised is True
