"""Settings: env loading, defaults, secret redaction."""
from __future__ import annotations

from pathlib import Path

from aeigis.config import Settings, load_settings


class TestLoadSettings:
    def test_defaults_without_env(self, monkeypatch, tmp_path):
        for var in (
            "OANDA_API_TOKEN",
            "OANDA_ACCOUNT_ID",
            "OANDA_API_URL",
            "CCXT_EXCHANGE",
            "CCXT_API_KEY",
            "CCXT_API_SECRET",
            "DERIV_API_TOKEN",
            "DERIV_APP_ID",
            "DERIV_ACCOUNT_ID",
            "DERIV_DEMO",
            "DERIV_REST_URL",
            "DERIV_PUBLIC_WS_URL",
            "DERIV_EXECUTION_DRILLS",
            "AEIGIS_DB_PATH",
        ):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.chdir(tmp_path)  # avoid picking up a local .env
        settings = load_settings(env_file=tmp_path / "nonexistent.env")
        assert settings.oanda_api_token is None
        assert settings.ccxt_exchange == "binance"
        assert settings.oanda_api_url == "https://api-fxpractice.oanda.com"
        assert settings.db_path == "data/aeigis_research.db"
        assert settings.oanda_configured is False
        assert settings.deriv_api_token is None
        assert settings.deriv_demo is True
        assert settings.deriv_configured is False
        assert settings.deriv_rest_url == "https://api.derivws.com"
        assert settings.deriv_execution_drills is False

    def test_reads_env_vars(self, monkeypatch):
        monkeypatch.setenv("OANDA_API_TOKEN", "tok-123")
        monkeypatch.setenv("OANDA_ACCOUNT_ID", "acc-456")
        monkeypatch.setenv("CCXT_EXCHANGE", "kraken")
        monkeypatch.setenv("AEIGIS_DB_PATH", "/tmp/x.db")
        monkeypatch.setenv("DERIV_API_TOKEN", "deriv-tok")
        monkeypatch.setenv("DERIV_APP_ID", "app-1")
        monkeypatch.setenv("DERIV_DEMO", "false")
        settings = load_settings(env_file=Path("/nonexistent.env"))
        assert settings.oanda_api_token == "tok-123"
        assert settings.oanda_account_id == "acc-456"
        assert settings.oanda_configured is True
        assert settings.ccxt_exchange == "kraken"
        assert settings.db_path == "/tmp/x.db"
        assert settings.deriv_api_token == "deriv-tok"
        assert settings.deriv_app_id == "app-1"
        assert settings.deriv_configured is True
        assert settings.deriv_demo is False

    def test_loads_from_dotenv_file(self, monkeypatch, tmp_path):
        monkeypatch.delenv("OANDA_API_TOKEN", raising=False)
        monkeypatch.delenv("CCXT_EXCHANGE", raising=False)
        env_file = tmp_path / ".env"
        env_file.write_text(
            "OANDA_API_TOKEN=from-file\nCCXT_EXCHANGE=coinbase\n"
        )
        settings = load_settings(env_file=env_file)
        assert settings.oanda_api_token == "from-file"
        assert settings.ccxt_exchange == "coinbase"

    def test_env_var_wins_over_file(self, monkeypatch, tmp_path):
        monkeypatch.setenv("CCXT_EXCHANGE", "kraken")
        env_file = tmp_path / ".env"
        env_file.write_text("CCXT_EXCHANGE=binance\n")
        settings = load_settings(env_file=env_file)
        assert settings.ccxt_exchange == "kraken"  # load_dotenv(override=False)


class TestRedaction:
    def test_redacted_hides_secrets(self):
        settings = Settings(
            oanda_api_token="secret-token",
            ccxt_api_key="key",
            ccxt_api_secret="secret",
            deriv_api_token="deriv-secret",
        )
        redacted = settings.redacted()
        assert redacted["oanda_api_token"] == "***"
        assert redacted["ccxt_api_key"] == "***"
        assert redacted["ccxt_api_secret"] == "***"
        assert redacted["deriv_api_token"] == "***"
        assert "secret-token" not in str(redacted)
        assert "deriv-secret" not in str(redacted)

    def test_repr_hides_secret_fields(self):
        settings = Settings(
            oanda_api_token="secret-token", deriv_api_token="deriv-secret"
        )
        assert "secret-token" not in repr(settings)
        assert "secret-token" not in str(settings)
        assert "deriv-secret" not in repr(settings)
        assert "deriv-secret" not in str(settings)

    def test_non_secret_fields_visible_in_repr(self):
        settings = Settings(ccxt_exchange="kraken", oanda_account_id="acc-1")
        assert "kraken" in repr(settings)
        assert "acc-1" in repr(settings)
