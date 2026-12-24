"""instagram through the real installed facet: pull, sign-in renewal and the doctor.

The fake Instagram Graph on 127.0.0.1 answers the refresh and the account
read. Only the test's own copy of the package points at it. No network, no
real token, and nothing under ~/.facet.
"""

from __future__ import annotations

from pathlib import Path

from byok_e2e_support import facet, facet_env
from instagram_e2e_support import (
    FAKE_TOKEN,
    RENEWED_TOKEN,
    assert_token_absent,
    make_registry,
    store_storage_secrets,
)
from instagram_fakes import fake_graph

PACKAGE = "instagram"
EXIT_OK = 0
#: A home path as long as a real one, so no test depends on a short temporary path.
LONG_HOME = "facet-home-" + "long-path-segment-" * 3
REFRESH = "/v27.0/refresh_access_token"
RENEWAL_LIFETIME_S = 5184000


def _scratch(tmp_path: Path, fake_url: str) -> tuple[dict[str, str], Path]:
    """The scratch home and env, with the package pulled from the test's copy."""
    home = tmp_path / LONG_HOME
    home.mkdir(exist_ok=True)
    registry = make_registry(tmp_path, fake_url)
    env = facet_env(home, registry)
    pulled = facet(["pull", "--package", PACKAGE, "--yes"], env, tmp_path)
    assert pulled.returncode == EXIT_OK, pulled.stderr
    store_storage_secrets(env, tmp_path)
    return env, home


def test_pull_then_store_the_token_and_the_doctor_reads_it(tmp_path: Path) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url)
        stored = facet(
            ["secret", "set", PACKAGE, "access-token"],
            env,
            tmp_path,
            stdin=FAKE_TOKEN + "\n",
        )
        assert stored.returncode == EXIT_OK, stored.stderr
        assert_token_absent(stored.stdout, stored.stderr)
        doctor = facet(["doctor", PACKAGE], env, tmp_path)
        assert "secret access-token" in doctor.stdout
        assert_token_absent(doctor.stdout, doctor.stderr)


def test_auth_login_renews_the_token_and_stores_its_expiry(tmp_path: Path) -> None:
    with fake_graph() as graph:
        graph.route(
            "GET",
            REFRESH,
            {"access_token": RENEWED_TOKEN, "expires_in": RENEWAL_LIFETIME_S},
        )
        env, _ = _scratch(tmp_path, graph.url)
        stored = facet(
            ["secret", "set", PACKAGE, "access-token"],
            env,
            tmp_path,
            stdin=FAKE_TOKEN + "\n",
        )
        assert stored.returncode == EXIT_OK, stored.stderr

        login = facet(["auth", "login", PACKAGE], env, tmp_path)
        assert login.returncode == EXIT_OK, login.stderr
        assert_token_absent(login.stdout, login.stderr)

        doctor = facet(["doctor", PACKAGE], env, tmp_path)
        assert doctor.returncode == EXIT_OK, doctor.stderr
        assert "token expiry" in doctor.stdout
        assert_token_absent(doctor.stdout, doctor.stderr)

        # A second renewal sends the renewed token, so the first one replaced the stored token.
        again = facet(["auth", "login", PACKAGE], env, tmp_path)
        assert again.returncode == EXIT_OK, again.stderr
        first, second = graph.seen(REFRESH)
        assert first["query"] == {"grant_type": "ig_refresh_token", "access_token": FAKE_TOKEN}
        assert second["query"] == {"grant_type": "ig_refresh_token", "access_token": RENEWED_TOKEN}
        assert_token_absent(again.stdout, again.stderr)


def test_the_full_doctor_reads_the_account_type(tmp_path: Path) -> None:
    with fake_graph() as graph:
        graph.route(
            "GET",
            "/v27.0/me",
            {"user_id": "17", "username": "facetlab", "account_type": "BUSINESS"},
        )
        env, _ = _scratch(tmp_path, graph.url)
        stored = facet(
            ["secret", "set", PACKAGE, "access-token"],
            env,
            tmp_path,
            stdin=FAKE_TOKEN + "\n",
        )
        assert stored.returncode == EXIT_OK, stored.stderr
        full = facet(["doctor", PACKAGE, "--full"], env, tmp_path)
        assert "account" in full.stdout
        assert "@facetlab (BUSINESS)" in full.stdout
        assert_token_absent(full.stdout, full.stderr)
