"""Tests for the reproducible reach-demo generator script."""

from reach.impact import analyze_impact
from scripts.create_demo_repo import create_demo_repo


def test_create_demo_repo_builds_valid_two_commit_demo(tmp_path):
    demo_dir = create_demo_repo(tmp_path / "reach-demo")

    report = analyze_impact(str(demo_dir), "HEAD~1", "HEAD")

    assert report["changed_functions"]["added"] == ["pricing.py::apply_loyalty_discount"]
    assert report["changed_functions"]["modified"] == ["pricing.py::calculate_tax"]
    assert report["changed_functions"]["deleted"] == ["pricing.py::legacy_fee"]
    assert report["changed_classes"]["modified"] == ["models.py::Order"]
    assert report["summary_counts"]["affected_routes"] == 1
    assert report["summary_counts"]["unique_background_jobs"] == 1
    assert report["untested_changed_functions"] == ["pricing.py::apply_loyalty_discount"]
