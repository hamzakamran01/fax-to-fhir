"""infra/scripts/demo_env.py: the demo VM's infra/.env has no placeholder left."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_env.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_env", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


demo_env = load()


def env_map(text: str) -> dict[str, str]:
    pairs = re.findall(r"^([A-Z0-9_]+)=(.*)$", text, flags=re.MULTILINE)
    return dict(pairs)


def test_every_placeholder_becomes_a_distinct_secret(tmp_path: Path) -> None:
    out = tmp_path / ".env"
    assert (
        demo_env.main(
            ["--domain", "Demo.Example.org", "--email", "ops@example.org", "--output", str(out)]
        )
        == 0
    )
    text = out.read_text(encoding="utf-8")
    values = env_map(text)
    assert not [k for k, v in values.items() if "change-me" in v]
    assert values["FAXFHIR_ENV"] == "demo"
    assert values["DEMO_DOMAIN"] == "demo.example.org"
    assert values["DEMO_ACME_EMAIL"] == "ops@example.org"
    replaced = [
        values[k]
        for k in (
            "APP_DB_PASSWORD",
            "S3_SECRET_KEY",
            "FAXFHIR_WEBHOOK_SECRETS",
            "MEDPLUM_DB_PASSWORD",
        )
    ]
    replaced.append(values["MEDPLUM_ADMIN_PASSWORD"])
    assert len(set(replaced)) == len(replaced)
    assert all(len(v) >= 32 for v in replaced)
    assert len(values["FAXFHIR_DEMO_PASSWORD"]) >= 16


def test_only_the_demo_password_is_printed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / ".env"
    demo_env.main(
        ["--domain", "demo.example.org", "--email", "ops@example.org", "--output", str(out)]
    )
    printed = capsys.readouterr().out
    values = env_map(out.read_text(encoding="utf-8"))
    assert values["FAXFHIR_DEMO_PASSWORD"] in printed
    assert values["MEDPLUM_ADMIN_PASSWORD"] not in printed
    assert values["APP_DB_PASSWORD"] not in printed


def test_existing_file_is_never_overwritten(tmp_path: Path) -> None:
    out = tmp_path / ".env"
    out.write_text("KEEP=1\n", encoding="utf-8")
    assert (
        demo_env.main(
            ["--domain", "demo.example.org", "--email", "ops@example.org", "--output", str(out)]
        )
        == 1
    )
    assert out.read_text(encoding="utf-8") == "KEEP=1\n"


@pytest.mark.parametrize(
    ("domain", "email"),
    [
        ("localhost", "ops@example.org"),
        ("bad domain.org", "ops@example.org"),
        ("demo.example.org", "nobody"),
    ],
)
def test_bad_domain_or_email_is_refused(tmp_path: Path, domain: str, email: str) -> None:
    out = tmp_path / ".env"
    assert demo_env.main(["--domain", domain, "--email", email, "--output", str(out)]) == 2
    assert not out.exists()
