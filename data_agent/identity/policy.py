"""Fail-closed policy decisions and source scope resolution.

All matching allow constraints are intersected, explicit deny wins. Downstream
connectors must enforce returned constraints on every access, including caches.
"""

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import or_, select

from data_agent.errors import DomainError
from data_agent.models import (
    AuditEvent,
    Environment,
    Grant,
    Membership,
    Project,
    Resource,
    now,
)

ACTIONS = {"discover", "query", "read", "export", "view_sql"}


@dataclass(frozen=True)
class ResourceRef:
    project_id: str
    resource_id: str


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    revision: int | None
    constraints: dict
    valid_until: int | None = None


@dataclass(frozen=True)
class Scope:
    tenant_id: str
    project_id: str
    environment_id: str
    user_id: str
    sources: tuple[dict, ...]
    fingerprint: str


def audit(
    db, principal, action, target, allowed, reason, project_id=None, revision=None
):
    payload = dict(
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        project_id=project_id,
        action=action,
        target_id=target,
        allowed=allowed,
        reason=reason,
        revision=revision,
    )
    db.add(AuditEvent(**payload))
    return payload


def project_member(db, principal, project_id):
    row = db.execute(
        select(Project, Membership)
        .join(Membership, Membership.project_id == Project.id)
        .where(
            Project.id == project_id,
            Project.tenant_id == principal.tenant_id,
            Project.status == "active",
            Membership.user_id == principal.user_id,
            Membership.status == "active",
        )
        .with_for_update(of=Project)
    ).first()
    if row is None:
        payload = audit(db, principal, "project.access", project_id, False, "NOT_FOUND")
        raise DomainError(404, "NOT_FOUND", payload)
    return row.Project, row.Membership


def require_admin(db, principal, project_id):
    project, member = project_member(db, principal, project_id)
    if member.role != "admin":
        payload = audit(
            db,
            principal,
            "project.manage",
            project_id,
            False,
            "ACTION_DENIED",
            project_id,
            project.access_revision,
        )
        raise DomainError(403, "ACTION_DENIED", payload)
    return project


def combine(constraint_sets):
    rows = {}
    columns = None
    masked = set()
    for constraint in constraint_sets:
        for rule in constraint.get("rows", []):
            key = rule["field"]
            values = set(rule["values"])
            rows[key] = values if key not in rows else rows[key] & values
        allowed = constraint.get("columns")
        if allowed is not None:
            columns = set(allowed) if columns is None else columns & set(allowed)
        masked.update(constraint.get("masked_columns", []))
    return {
        "rows": [
            {"field": key, "op": "in", "values": sorted(rows[key])}
            for key in sorted(rows)
        ],
        "columns": sorted(columns) if columns is not None else None,
        "masked_columns": sorted(masked),
    }


class Policy:
    def __init__(self, db):
        self.db = db

    def authorize(
        self, principal, action: str, resource_ref: ResourceRef, *, record=True
    ) -> Decision:
        project, member = project_member(self.db, principal, resource_ref.project_id)
        resource = self.db.scalar(
            select(Resource).where(
                Resource.id == resource_ref.resource_id,
                Resource.project_id == project.id,
                Resource.tenant_id == principal.tenant_id,
            )
        )
        reason = "ACTION_DENIED"
        constraints = {}
        expiry = None
        if resource is None:
            reason = "NOT_FOUND"
        elif action in ACTIONS:
            env = self.db.get(Environment, resource.environment_id)
            if env.status != "active" or resource.status != "active":
                reason = "RESOURCE_UNAVAILABLE"
            elif (action == "read" and resource.kind != "knowledge") or (
                action in {"query", "view_sql"} and resource.kind != "dataset"
            ):
                reason = "ACTION_DENIED"
            else:
                grants = self.db.scalars(
                    select(Grant).where(
                        Grant.resource_id == resource.id,
                        Grant.action == action,
                        or_(Grant.expires_at.is_(None), Grant.expires_at > now()),
                        or_(
                            (Grant.subject_kind == "user")
                            & (Grant.subject_id == principal.user_id),
                            (Grant.subject_kind == "role")
                            & (Grant.subject_id == member.role),
                        ),
                    )
                ).all()
                if any(g.effect == "deny" for g in grants):
                    reason = "EXPLICIT_DENY"
                elif grants:
                    reason = "ALLOWED"
                    constraints = combine([grant.constraints for grant in grants])
                    expiry = min(
                        (g.expires_at for g in grants if g.expires_at is not None),
                        default=None,
                    )
        if reason == "ALLOWED" and action in {"export", "view_sql"}:
            data_action = "query" if resource.kind == "dataset" else "read"
            data_access = self.authorize(
                principal, data_action, resource_ref, record=False
            )
            if not data_access.allowed:
                reason, constraints = "DATA_ACCESS_REQUIRED", {}
            else:
                constraints = combine([constraints, data_access.constraints])
                expiry = min(
                    (
                        value
                        for value in [expiry, data_access.valid_until]
                        if value is not None
                    ),
                    default=None,
                )
        result = Decision(
            reason == "ALLOWED", reason, project.access_revision, constraints, expiry
        )
        if record:
            audit(
                self.db,
                principal,
                action,
                resource_ref.resource_id,
                result.allowed,
                reason,
                project.id,
                project.access_revision,
            )
        return result

    def require(self, principal, action, ref):
        decision = self.authorize(principal, action, ref, record=False)
        payload = audit(
            self.db,
            principal,
            action,
            ref.resource_id,
            decision.allowed,
            decision.reason,
            ref.project_id,
            decision.revision,
        )
        if not decision.allowed:
            hidden = action == "discover" or decision.reason == "NOT_FOUND"
            raise DomainError(
                404 if hidden else 403,
                "NOT_FOUND" if hidden else decision.reason,
                payload,
            )
        return decision

    def resolve_scope(self, principal, project_id, source_ids) -> Scope:
        project, _ = project_member(self.db, principal, project_id)
        env = self.db.scalar(
            select(Environment).where(Environment.project_id == project.id)
        )
        if env.status != "active":
            payload = audit(
                self.db,
                principal,
                "scope.resolve",
                project_id,
                False,
                "RESOURCE_UNAVAILABLE",
                project_id,
                project.access_revision,
            )
            raise DomainError(403, "RESOURCE_UNAVAILABLE", payload)
        resolved = []
        for source_id in sorted(set(source_ids)):
            ref = ResourceRef(project.id, source_id)
            discover = self.require(principal, "discover", ref)
            source = self.db.get(Resource, source_id)
            action = "query" if source.kind == "dataset" else "read"
            decision = self.require(principal, action, ref)
            resolved.append(
                {
                    "id": source.id,
                    "version": source.source_version,
                    "action": action,
                    "constraints": decision.constraints,
                    "valid_until": min(
                        (
                            value
                            for value in [discover.valid_until, decision.valid_until]
                            if value is not None
                        ),
                        default=None,
                    ),
                }
            )
        if not resolved:
            raise DomainError(422, "INVALID_SELECTION")
        data = dict(
            tenant_id=principal.tenant_id,
            project_id=project.id,
            environment_id=env.id,
            user_id=principal.user_id,
            sources=tuple(resolved),
        )
        # Hash effective data access, not configuration or export permissions.
        fingerprint = hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        audit(
            self.db,
            principal,
            "scope.resolve",
            project.id,
            True,
            "ALLOWED",
            project.id,
            project.access_revision,
        )
        return Scope(**data, fingerprint=fingerprint)

    def workspace(self, principal, project_id):
        project, member = project_member(self.db, principal, project_id)
        env = self.db.scalar(
            select(Environment).where(Environment.project_id == project.id)
        )
        sources = []
        for resource in self.db.scalars(
            select(Resource)
            .where(Resource.project_id == project.id, Resource.status == "active")
            .order_by(Resource.id)
        ):
            ref = ResourceRef(project.id, resource.id)
            if not self.authorize(principal, "discover", ref, record=False).allowed:
                continue
            decisions = {
                action: self.authorize(principal, action, ref, record=False)
                for action in sorted(ACTIONS)
            }
            sources.append(
                {
                    "id": resource.id,
                    "name": resource.name,
                    "kind": resource.kind,
                    "source_version": resource.source_version,
                    "actions": [
                        key for key, value in decisions.items() if value.allowed
                    ],
                    "scope": {
                        key: value.constraints
                        for key, value in decisions.items()
                        if value.allowed and key in {"query", "read"}
                    },
                }
            )
        audit(
            self.db,
            principal,
            "workspace.read",
            project.id,
            True,
            "ALLOWED",
            project.id,
            project.access_revision,
        )
        return {
            "project_id": project.id,
            "environment_id": env.id,
            "status": env.status,
            "environment_revision": env.current_revision,
            "access_revision": project.access_revision,
            "actions": ["project.manage"]
            if member.role == "admin"
            else (["audit.read"] if member.role == "auditor" else []),
            "sources": sources,
            "agent_versions": self.available_agents(principal, project_id),
        }

    def available_agents(self, principal, project_id):
        from data_agent.models import AgentVersion, ProjectAgent

        rows = self.db.scalars(
            select(AgentVersion)
            .join(ProjectAgent, ProjectAgent.agent_version_id == AgentVersion.id)
            .where(
                AgentVersion.tenant_id == principal.tenant_id,
                ProjectAgent.project_id == project_id,
                AgentVersion.enabled.is_(True),
                ProjectAgent.enabled.is_(True),
            )
        ).all()
        return [
            {"id": row.id, "name": row.name, "version": row.version} for row in rows
        ]
