"""Response shapes for GET /api/tasks/stats."""

from marshmallow import Schema, fields


class TaskCountsSchema(Schema):
    """Observation counts split into three disjoint processing stages."""

    total = fields.Integer(required=True)
    new = fields.Integer(required=True)
    in_progress = fields.Integer(required=True)
    completed = fields.Integer(required=True)


class TelescopeTaskStatsSchema(Schema):
    """A telescope and the tasks assigned to it, including unnamed scopes."""

    scope_id = fields.Integer(required=True)
    name = fields.String(required=True, allow_none=True)
    counts = fields.Nested(TaskCountsSchema, required=True)


class ProjectTaskStatsSchema(Schema):
    """A project and the tasks linked to it."""

    project_id = fields.Integer(required=True)
    name = fields.String(required=True)
    counts = fields.Nested(TaskCountsSchema, required=True)


class TaskStatisticsSchema(Schema):
    """Observatory totals and independent telescope and project breakdowns."""

    overall = fields.Nested(TaskCountsSchema, required=True)
    telescopes = fields.List(fields.Nested(TelescopeTaskStatsSchema), required=True)
    projects = fields.List(fields.Nested(ProjectTaskStatsSchema), required=True)
