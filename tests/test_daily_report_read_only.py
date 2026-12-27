from pathlib import Path


def test_daily_report_job_never_writes_repository_state():
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/scanner.yml"
    job = workflow.read_text(encoding="utf-8").split("\n  daily_report:\n", 1)[1]

    assert "contents: read" in job
    assert "contents: write" not in job
    assert "git push" not in job
    assert "git commit" not in job
