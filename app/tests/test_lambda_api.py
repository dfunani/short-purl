"""Unit tests for migration Lambda handlers in app.lambda.api."""

from __future__ import annotations

import importlib
import json
from unittest.mock import MagicMock, patch

migration_api = importlib.import_module("app.lambda.api")


def _body(response: dict) -> dict:
    return json.loads(response["body"])


class TestCloseLockConnection:
    def test_logs_warning_when_close_fails(self):
        mock_conn = MagicMock()
        mock_conn.close.side_effect = RuntimeError("close failed")

        with patch.object(migration_api.logger, "warning") as mock_warning:
            migration_api._close_lock_connection(mock_conn)

        mock_conn.execute.assert_called_once()
        mock_warning.assert_called()
        assert any("closing migration lock connection" in str(c) for c in mock_warning.call_args_list)


class TestAcquireMigrationLock:
    def setup_method(self):
        migration_api._lock_connection = None

    def teardown_method(self):
        migration_api._lock_connection = None

    def test_returns_true_when_lock_acquired(self):
        mock_conn = MagicMock()
        result = MagicMock()
        result.scalar.return_value = True
        mock_conn.execute.return_value = result

        with patch.object(migration_api.engine, "connect", return_value=mock_conn):
            assert migration_api.acquire_migration_lock() is True

        assert migration_api._lock_connection is mock_conn

    def test_returns_false_when_lock_held(self):
        mock_conn = MagicMock()
        result = MagicMock()
        result.scalar.return_value = False
        mock_conn.execute.return_value = result

        with patch.object(migration_api.engine, "connect", return_value=mock_conn):
            assert migration_api.acquire_migration_lock() is False

        mock_conn.close.assert_called_once()
        assert migration_api._lock_connection is None

    def test_returns_none_on_db_error(self):
        with patch.object(migration_api.engine, "connect", side_effect=RuntimeError("db down")):
            assert migration_api.acquire_migration_lock() is None

        assert migration_api._lock_connection is None

    def test_closes_connection_when_execute_fails_after_connect(self):
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = RuntimeError("execute failed")

        with patch.object(migration_api.engine, "connect", return_value=mock_conn):
            assert migration_api.acquire_migration_lock() is None

        assert migration_api._lock_connection is None
        mock_conn.close.assert_called_once()

    def test_releases_existing_lock_before_reacquire(self):
        existing = MagicMock()
        new_conn = MagicMock()
        result = MagicMock()
        result.scalar.return_value = True
        new_conn.execute.return_value = result
        existing.execute.return_value = result
        migration_api._lock_connection = existing

        with patch.object(migration_api.engine, "connect", return_value=new_conn):
            assert migration_api.acquire_migration_lock() is True

        existing.close.assert_called()
        assert migration_api._lock_connection is new_conn

    def test_error_cleanup_when_lock_connection_set(self):
        mock_conn = MagicMock()
        result = MagicMock()
        result.scalar.return_value = True
        mock_conn.execute.return_value = result
        mock_conn.close.side_effect = RuntimeError("close also failed")

        with (
            patch.object(migration_api.engine, "connect", return_value=mock_conn),
            patch.object(migration_api.logger, "info", side_effect=RuntimeError("log failed")),
        ):
            assert migration_api.acquire_migration_lock() is None

        assert migration_api._lock_connection is None
        mock_conn.close.assert_called()


class TestReleaseMigrationLock:
    def setup_method(self):
        migration_api._lock_connection = None

    def teardown_method(self):
        migration_api._lock_connection = None

    def test_returns_false_when_no_lock_held(self):
        assert migration_api.release_migration_lock() is False

    def test_success_when_unlock_true(self):
        mock_conn = MagicMock()
        result = MagicMock()
        result.scalar.return_value = True
        mock_conn.execute.return_value = result
        migration_api._lock_connection = mock_conn

        assert migration_api.release_migration_lock() is True
        mock_conn.close.assert_called_once()
        assert migration_api._lock_connection is None

    def test_returns_false_when_unlock_false(self):
        mock_conn = MagicMock()
        result = MagicMock()
        result.scalar.return_value = False
        mock_conn.execute.return_value = result
        migration_api._lock_connection = mock_conn

        assert migration_api.release_migration_lock() is False
        mock_conn.close.assert_called_once()
        assert migration_api._lock_connection is None

    def test_returns_false_on_execute_error(self):
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = RuntimeError("unlock failed")
        migration_api._lock_connection = mock_conn

        assert migration_api.release_migration_lock() is False
        mock_conn.close.assert_called_once()
        assert migration_api._lock_connection is None

    def test_logs_warning_when_close_fails(self):
        mock_conn = MagicMock()
        result = MagicMock()
        result.scalar.return_value = True
        mock_conn.execute.return_value = result
        mock_conn.close.side_effect = RuntimeError("close failed")
        migration_api._lock_connection = mock_conn

        with patch.object(migration_api.logger, "warning") as mock_warning:
            assert migration_api.release_migration_lock() is True

        assert migration_api._lock_connection is None
        assert any("closing migration lock connection" in str(c) for c in mock_warning.call_args_list)


class TestLockConflictOrErrorResponse:
    def test_none_when_acquired(self):
        assert migration_api._lock_conflict_or_error_response(True) is None

    def test_409_when_held(self):
        response = migration_api._lock_conflict_or_error_response(False)
        assert response["statusCode"] == 409
        assert "already in progress" in _body(response)["message"]

    def test_500_when_error(self):
        response = migration_api._lock_conflict_or_error_response(None)
        assert response["statusCode"] == 500
        assert "connectivity" in _body(response)["message"].lower()


class TestMigrateGetVersionList:
    @patch.object(migration_api, "_get_history_entries")
    def test_happy_path_no_lock(self, mock_history):
        mock_history.return_value = [
            {
                "revision": "abc123",
                "down_revision": None,
                "doc": "initial",
                "branch_label": None,
                "is_head": True,
            }
        ]

        with patch.object(migration_api, "acquire_migration_lock") as mock_lock:
            response = migration_api.migrate_get_version_list({})

        mock_lock.assert_not_called()
        assert response["statusCode"] == 200
        body = _body(response)
        assert body["status"] == "success"
        assert len(body["versions"]) == 1
        assert "abc123" in body["summary"]

    @patch.object(migration_api, "_get_history_entries", side_effect=RuntimeError("boom"))
    def test_returns_500_on_error(self, _mock_history):
        response = migration_api.migrate_get_version_list({})
        assert response["statusCode"] == 500
        assert _body(response)["error_type"] == "RuntimeError"


class TestMigrateGetCurrentVersion:
    @patch.object(migration_api, "_get_script_directory")
    @patch.object(migration_api, "_get_current_revision", return_value="abc123")
    def test_reuses_single_script_directory(self, _mock_rev, mock_script_dir):
        script = MagicMock()
        rev = MagicMock()
        rev.doc = "initial"
        script.get_revision.return_value = rev
        script.get_current_head.return_value = "abc123"
        mock_script_dir.return_value = script

        with patch.object(migration_api, "acquire_migration_lock") as mock_lock:
            response = migration_api.migrate_get_current_version({})

        mock_lock.assert_not_called()
        mock_script_dir.assert_called_once()
        assert response["statusCode"] == 200
        body = _body(response)
        assert body["current"] == "abc123"
        assert body["is_head"] is True
        assert body["description"] == "initial"


class TestMigrateUpgrade:
    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "upgrade")
    @patch.object(migration_api, "_revision_info")
    @patch.object(migration_api, "_get_current_revision")
    @patch.object(migration_api, "acquire_migration_lock", return_value=True)
    def test_happy_path(
        self,
        mock_acquire,
        mock_current,
        mock_info,
        mock_upgrade,
        mock_release,
    ):
        mock_current.side_effect = ["rev1", "rev2"]
        mock_info.side_effect = [
            {"revision": "rev1", "description": "before", "is_head": False},
            {"revision": "rev2", "description": "after", "is_head": True},
        ]

        response = migration_api.migrate_upgrade({"revision": "head"})

        mock_upgrade.assert_called_once_with(revision="head")
        mock_acquire.assert_called_once()
        mock_release.assert_called_once()
        assert response["statusCode"] == 200
        body = _body(response)
        assert body["before"]["revision"] == "rev1"
        assert body["after"]["revision"] == "rev2"
        assert body["status"] == "success"

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "upgrade")
    @patch.object(migration_api, "acquire_migration_lock", return_value=False)
    def test_409_when_lock_held(self, mock_acquire, mock_upgrade, mock_release):
        response = migration_api.migrate_upgrade({})

        assert response["statusCode"] == 409
        mock_upgrade.assert_not_called()
        mock_release.assert_not_called()
        mock_acquire.assert_called_once()

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "upgrade")
    @patch.object(migration_api, "acquire_migration_lock", return_value=None)
    def test_500_when_lock_acquire_fails(self, mock_acquire, mock_upgrade, mock_release):
        response = migration_api.migrate_upgrade({})

        assert response["statusCode"] == 500
        mock_upgrade.assert_not_called()
        mock_release.assert_not_called()

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "upgrade")
    @patch.object(migration_api, "acquire_migration_lock", return_value=True)
    def test_400_for_non_dict_event(self, _mock_acquire, mock_upgrade, mock_release):
        response = migration_api.migrate_upgrade("not-a-dict")

        assert response["statusCode"] == 400
        mock_upgrade.assert_not_called()
        mock_release.assert_called_once()

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "_get_current_revision", return_value="rev1")
    @patch.object(
        migration_api,
        "_revision_info",
        return_value={"revision": "rev1", "description": None, "is_head": False},
    )
    @patch.object(migration_api, "upgrade", side_effect=RuntimeError("migrate failed"))
    @patch.object(migration_api, "acquire_migration_lock", return_value=True)
    def test_500_releases_lock_on_exception(
        self,
        _mock_acquire,
        mock_upgrade,
        _mock_info,
        _mock_current,
        mock_release,
    ):
        response = migration_api.migrate_upgrade({})

        assert response["statusCode"] == 500
        assert _body(response)["error_type"] == "RuntimeError"
        mock_upgrade.assert_called_once()
        mock_release.assert_called_once()


class TestMigrateDowngrade:
    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "downgrade")
    @patch.object(migration_api, "_revision_info")
    @patch.object(migration_api, "_get_current_revision")
    @patch.object(migration_api, "acquire_migration_lock", return_value=True)
    def test_happy_path(
        self,
        mock_acquire,
        mock_current,
        mock_info,
        mock_downgrade,
        mock_release,
    ):
        mock_current.side_effect = ["rev2", "rev1"]
        mock_info.side_effect = [
            {"revision": "rev2", "description": None, "is_head": True},
            {"revision": "rev1", "description": None, "is_head": False},
        ]

        response = migration_api.migrate_downgrade({"revision": "-1"})

        mock_downgrade.assert_called_once_with(revision="-1")
        mock_acquire.assert_called_once()
        mock_release.assert_called_once()
        assert response["statusCode"] == 200
        body = _body(response)
        assert body["before"]["revision"] == "rev2"
        assert body["after"]["revision"] == "rev1"

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "downgrade")
    @patch.object(migration_api, "acquire_migration_lock", return_value=False)
    def test_409_when_lock_held(self, _mock_acquire, mock_downgrade, mock_release):
        response = migration_api.migrate_downgrade({})
        assert response["statusCode"] == 409
        mock_downgrade.assert_not_called()
        mock_release.assert_not_called()

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "downgrade")
    @patch.object(migration_api, "acquire_migration_lock", return_value=True)
    def test_400_for_non_dict_event(self, _mock_acquire, mock_downgrade, mock_release):
        response = migration_api.migrate_downgrade("not-a-dict")

        assert response["statusCode"] == 400
        assert "expected a dict" in _body(response)["message"]
        mock_downgrade.assert_not_called()
        mock_release.assert_called_once()

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "_get_current_revision", return_value="rev2")
    @patch.object(
        migration_api,
        "_revision_info",
        return_value={"revision": "rev2", "description": None, "is_head": True},
    )
    @patch.object(migration_api, "downgrade", side_effect=RuntimeError("downgrade failed"))
    @patch.object(migration_api, "acquire_migration_lock", return_value=True)
    def test_500_on_exception(
        self,
        _mock_acquire,
        mock_downgrade,
        _mock_info,
        _mock_current,
        mock_release,
    ):
        response = migration_api.migrate_downgrade({})

        assert response["statusCode"] == 500
        assert _body(response)["error_type"] == "RuntimeError"
        mock_downgrade.assert_called_once()
        mock_release.assert_called_once()

    @patch.object(migration_api, "release_migration_lock")
    @patch.object(migration_api, "downgrade")
    @patch.object(migration_api, "_revision_info")
    @patch.object(migration_api, "_get_current_revision")
    @patch.object(migration_api, "acquire_migration_lock", return_value=True)
    def test_summary_includes_description(
        self,
        _mock_acquire,
        mock_current,
        mock_info,
        _mock_downgrade,
        _mock_release,
    ):
        mock_current.side_effect = ["rev2", "rev1"]
        mock_info.side_effect = [
            {"revision": "rev2", "description": None, "is_head": True},
            {"revision": "rev1", "description": "add users", "is_head": False},
        ]

        response = migration_api.migrate_downgrade({"revision": "-1"})

        assert response["statusCode"] == 200
        body = _body(response)
        assert "add users" in body["summary"]
        assert body["summary"] == "rev2 -> rev1 (add users)"


class TestAlembicWrappers:
    @patch.object(migration_api, "Config")
    def test_alembic_config_sets_script_location(self, mock_config_cls):
        cfg = MagicMock()
        mock_config_cls.return_value = cfg

        result = migration_api._alembic_config()

        mock_config_cls.assert_called_once_with(str(migration_api._ALEMBIC_INI))
        cfg.set_main_option.assert_called_once_with(
            "script_location",
            str(migration_api._PROJECT_ROOT / "migrations"),
        )
        assert result is cfg

    @patch.object(migration_api.command, "upgrade")
    @patch.object(migration_api, "_alembic_config")
    def test_upgrade_wrapper(self, mock_cfg, mock_upgrade):
        cfg = MagicMock()
        mock_cfg.return_value = cfg

        migration_api.upgrade("head")

        mock_upgrade.assert_called_once_with(cfg, "head")

    @patch.object(migration_api.command, "downgrade")
    @patch.object(migration_api, "_alembic_config")
    def test_downgrade_wrapper(self, mock_cfg, mock_downgrade):
        cfg = MagicMock()
        mock_cfg.return_value = cfg

        migration_api.downgrade("-1")

        mock_downgrade.assert_called_once_with(cfg, "-1")


class TestScriptHelpers:
    @patch.object(migration_api.ScriptDirectory, "from_config")
    @patch.object(migration_api, "_alembic_config")
    def test_get_script_directory(self, mock_cfg, mock_from_config):
        cfg = MagicMock()
        mock_cfg.return_value = cfg
        script = MagicMock()
        mock_from_config.return_value = script

        assert migration_api._get_script_directory() is script
        mock_from_config.assert_called_once_with(cfg)

    @patch.object(migration_api, "MigrationContext")
    def test_get_current_revision(self, mock_mctx_cls):
        mock_conn = MagicMock()
        mock_conn.__enter__ = MagicMock(return_value=mock_conn)
        mock_conn.__exit__ = MagicMock(return_value=False)
        mctx = MagicMock()
        mctx.get_current_revision.return_value = "rev123"
        mock_mctx_cls.configure.return_value = mctx

        with patch.object(migration_api.engine, "connect", return_value=mock_conn):
            assert migration_api._get_current_revision() == "rev123"

        mock_mctx_cls.configure.assert_called_once_with(mock_conn)

    @patch.object(migration_api, "_get_script_directory")
    def test_get_history_entries_formats_down_revision(self, mock_script_dir):
        rev_str = MagicMock()
        rev_str.revision = "r2"
        rev_str.down_revision = "r1"
        rev_str.doc = "  second  "
        rev_str.branch_label = None
        rev_str.is_head = True

        rev_list = MagicMock()
        rev_list.revision = "r3"
        rev_list.down_revision = ["a", "b"]
        rev_list.doc = None
        rev_list.branch_label = "branch"
        rev_list.is_head = False

        rev_empty = MagicMock()
        rev_empty.revision = "r0"
        rev_empty.down_revision = None
        rev_empty.doc = ""
        rev_empty.branch_label = None
        rev_empty.is_head = False

        script = MagicMock()
        script.walk_revisions.return_value = [rev_str, rev_list, rev_empty]
        mock_script_dir.return_value = script

        entries = migration_api._get_history_entries()

        assert entries[0]["down_revision"] == "r1"
        assert entries[0]["doc"] == "second"
        assert entries[1]["down_revision"] == ["a", "b"]
        assert entries[1]["doc"] is None
        assert entries[2]["down_revision"] == []
        assert entries[2]["doc"] is None


class TestMigrateGetVersionListFormatting:
    @patch.object(migration_api, "_get_history_entries")
    def test_formats_list_down_revision_in_summary(self, mock_history):
        mock_history.return_value = [
            {
                "revision": "merge1",
                "down_revision": ["left", "right"],
                "doc": "merge heads",
                "branch_label": None,
                "is_head": True,
            },
            {
                "revision": "base1",
                "down_revision": [],
                "doc": None,
                "branch_label": None,
                "is_head": False,
            },
        ]

        response = migration_api.migrate_get_version_list({})

        assert response["statusCode"] == 200
        summary = _body(response)["summary"]
        assert "left, right -> merge1 (head), merge heads" in summary
        assert "base -> base1, (no description)" in summary


class TestMigrateGetCurrentVersionErrors:
    @patch.object(migration_api, "_get_current_revision", side_effect=RuntimeError("db unavailable"))
    def test_returns_500_on_error(self, _mock_rev):
        response = migration_api.migrate_get_current_version({})

        assert response["statusCode"] == 500
        body = _body(response)
        assert body["error_type"] == "RuntimeError"
        assert "db unavailable" in body["message"]


class TestRevisionInfo:
    def test_none_revision(self):
        assert migration_api._revision_info(None) == {
            "revision": None,
            "description": None,
            "is_head": False,
        }

    @patch.object(migration_api, "_get_script_directory")
    def test_with_revision(self, mock_script_dir):
        script = MagicMock()
        rev = MagicMock()
        rev.doc = "  create tables  "
        script.get_revision.return_value = rev
        script.get_current_head.return_value = "abc"
        mock_script_dir.return_value = script

        info = migration_api._revision_info("abc")

        assert info == {
            "revision": "abc",
            "description": "create tables",
            "is_head": True,
        }

    @patch.object(migration_api, "_get_script_directory")
    def test_missing_revision_object(self, mock_script_dir):
        script = MagicMock()
        script.get_revision.return_value = None
        script.get_current_head.return_value = "head"
        mock_script_dir.return_value = script

        info = migration_api._revision_info("orphan")

        assert info == {
            "revision": "orphan",
            "description": None,
            "is_head": False,
        }
