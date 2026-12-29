"""GET /api/tasks/stats and the task stats command share the same counts."""

import os
import subprocess
import sys
import unittest
from contextlib import closing
from unittest.mock import patch

from flask_jwt_extended import create_access_token

from hevelius import db
from hevelius.api import app
from tests.dbtest import use_repository


class TestTaskStatistics(unittest.TestCase):
    """Exercise both entry points against a migrated repository."""

    def setUp(self):
        self.client = app.test_client()
        with app.app_context():
            token = create_access_token(identity=1)
        self.headers = {"Authorization": f"Bearer {token}"}

    def fetch(self, config):
        """Request the summary using the temporary database."""
        with patch.dict(os.environ, HEVELIUS_DB_NAME=config["database"]):
            response = self.client.get("/api/tasks/stats", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_requires_login(self):
        """Match the access rules of the task list and histogram."""
        self.assertEqual(self.client.get("/api/tasks/stats").status_code, 401)

    @use_repository(load_test_data=None)
    def test_empty_database(self, config):
        """Keep overall counts when no telescopes or projects exist."""
        self.assertEqual(self.fetch(config), {
            "overall": {"total": 0, "new": 0, "in_progress": 0, "completed": 0},
            "telescopes": [],
            "projects": [],
        })

    @staticmethod
    def seed(config):
        """Add shared tasks, unlinked tasks, templates and a deleted row."""
        with closing(db.connect(config)) as cnx:
            db.run_query(cnx, "INSERT INTO task_states (id, name) VALUES (2, 'ACTIVE'), (3, 'QUEUED'), "
                              "(4, 'EXECUTED'), (5, 'PREVIEW'), (6, 'DONE'), (-1, 'DELETED')")
            db.run_query(cnx, "INSERT INTO telescopes (scope_id, name) VALUES (0, NULL)")
            db.run_query(cnx, """INSERT INTO projects (project_id, name, scope_id)
                                 VALUES (12, 'Empty', 1), (11, 'M51', 1), (10, 'Deep field', 1)""")
            db.run_query(cnx, """
                INSERT INTO tasks (task_id, user_id, scope_id, state) VALUES
                    (1, 1, 1, 1), (2, 2, 1, 2), (3, 1, 2, 3), (4, 2, 2, 4),
                    (5, 2, 1, 5), (6, 1, 1, 6), (7, 1, 1, 0), (8, 1, 1, -1)
            """)
            # A completed frame belongs to both projects. Some tasks have no project.
            db.run_query(cnx, """INSERT INTO task_projects (task_id, project_id)
                                 VALUES (1, 10), (2, 11), (6, 10), (6, 11), (7, 10), (8, 12)""")

    @use_repository(load_test_data="tests/test-data-basic.psql")
    def test_shared_and_unlinked_observations(self, config):
        """Count each observation once in every applicable group."""
        self.seed(config)
        data = self.fetch(config)
        zero = {"total": 0, "new": 0, "in_progress": 0, "completed": 0}
        self.assertEqual(data["overall"], {"total": 6, "new": 1, "in_progress": 4, "completed": 1})
        self.assertEqual(data["telescopes"], [
            {"scope_id": 0, "name": None, "counts": zero},
            {"scope_id": 1, "name": "test-scope",
             "counts": {"total": 4, "new": 1, "in_progress": 2, "completed": 1}},
            {"scope_id": 2, "name": "test-scope2",
             "counts": {"total": 2, "new": 0, "in_progress": 2, "completed": 0}},
        ])
        self.assertEqual(data["projects"], [
            {"project_id": 10, "name": "Deep field",
             "counts": {"total": 2, "new": 1, "in_progress": 0, "completed": 1}},
            {"project_id": 11, "name": "M51",
             "counts": {"total": 2, "new": 0, "in_progress": 1, "completed": 1}},
            {"project_id": 12, "name": "Empty", "counts": zero},
        ])

    @use_repository(load_test_data="tests/test-data-basic.psql")
    def test_task_stats_cli(self, config):
        """Check the installed command syntax and representative output rows."""
        self.seed(config)
        result = subprocess.run(
            [sys.executable, "bin/hevelius", "task", "stats"], check=False,
            env=dict(os.environ, HEVELIUS_DB_NAME=config["database"]),
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"All tasks\s+6\s+1\s+4\s+1\b")
        self.assertRegex(result.stdout, r"test-scope2\s+2\s+0\s+2\s+0\b")
        self.assertRegex(result.stdout, r"Deep field\s+2\s+1\s+0\s+1\b")
