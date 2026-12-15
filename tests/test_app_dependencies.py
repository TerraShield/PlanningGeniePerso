"""Tests for replaceable application infrastructure dependencies."""

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import (
    build_session_service,
    create_app,
    get_db_manager,
    get_identity_provider,
    get_session_service_factory,
)
from auth.session_service import SessionService
from auth_test_support import FakeIdentityProvider
from db.connection import DatabaseConnectionManager
from repositories.session_repository import SessionRepository


class ApplicationDependencyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "isolated-test.sqlite"
        self.db_manager = DatabaseConnectionManager(self.db_path)
        self.identity_provider = FakeIdentityProvider("auth.test")
        self.custom_factory = lambda conn: SessionService(SessionRepository(conn))
        self.application = create_app(
            db_manager_override=self.db_manager,
            identity_provider=self.identity_provider,
            session_service_factory=self.custom_factory,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _request(self):
        from starlette.requests import Request

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
            "root_path": "",
            "app": self.application,
        }
        return Request(scope)

    def test_database_manager_is_injected_per_application(self):
        self.assertIs(get_db_manager(self._request()), self.db_manager)

    def test_identity_provider_is_injected_per_application(self):
        self.assertIs(
            get_identity_provider(self._request()),
            self.identity_provider,
        )

    def test_session_service_factory_is_injected_per_application(self):
        self.assertIs(
            get_session_service_factory(self._request()),
            self.custom_factory,
        )

    def test_default_session_service_factory_uses_supplied_connection(self):
        conn = sqlite3.connect(":memory:")
        try:
            service = build_session_service(conn)
            self.assertIsInstance(service, SessionService)
            self.assertIsInstance(service.repository, SessionRepository)
            self.assertIs(service.repository.conn, conn)
        finally:
            conn.close()

    def test_lifespan_initializes_application_database(self):
        async def run_lifespan():
            async with self.application.router.lifespan_context(self.application):
                with self.db_manager.connect() as conn:
                    row = conn.execute(
                        """
                        SELECT name
                        FROM sqlite_master
                        WHERE type = 'table'
                          AND name = 'preferences_couleurs_agent';
                        """
                    ).fetchone()
                    self.assertIsNotNone(row)

        asyncio.run(run_lifespan())

    def test_two_applications_keep_independent_dependencies(self):
        other_manager = DatabaseConnectionManager(
            Path(self.temp_dir.name) / "other.sqlite"
        )
        other_provider = FakeIdentityProvider("other.user")
        other_app = create_app(
            db_manager_override=other_manager,
            identity_provider=other_provider,
        )

        self.assertIs(get_db_manager(self._request()), self.db_manager)
        self.assertIs(
            get_db_manager(self._request_for(other_app)),
            other_manager,
        )
        self.assertIs(
            get_identity_provider(self._request_for(other_app)),
            other_provider,
        )

    def _request_for(self, application):
        from starlette.requests import Request

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
            "root_path": "",
            "app": application,
        }
        return Request(scope)


if __name__ == "__main__":
    unittest.main()
