"""Transactional management operations. Call within a request transaction."""

from sqlalchemy import select, update

from data_agent.errors import DomainError
from data_agent.identity.policy import audit, require_admin
from data_agent.models import (
    Environment,
    EnvironmentRevision,
    Grant,
    Membership,
    Project,
    Resource,
    User,
)
from data_agent.schemas import EnvironmentConfig


def changed(db, project):
    db.execute(
        update(Project)
        .where(Project.id == project.id)
        .values(access_revision=Project.access_revision + 1)
    )


def create_project(db, principal, body):
    if principal.tenant_role != "admin":
        payload = audit(
            db, principal, "project.create", principal.tenant_id, False, "ACTION_DENIED"
        )
        raise DomainError(403, "ACTION_DENIED", payload)
    project = Project(tenant_id=principal.tenant_id, name=body.name)
    db.add(project)
    db.flush()
    db.add(
        Membership(
            tenant_id=project.tenant_id,
            project_id=project.id,
            user_id=principal.user_id,
            role="admin",
        )
    )
    env = Environment(tenant_id=project.tenant_id, project_id=project.id)
    db.add(env)
    db.flush()
    db.add(
        EnvironmentRevision(
            tenant_id=project.tenant_id,
            project_id=project.id,
            environment_id=env.id,
            revision=1,
            config=EnvironmentConfig().model_dump(),
            actor_id=principal.user_id,
            reason="Project created",
        )
    )
    audit(db, principal, "project.create", project.id, True, "ALLOWED", project.id, 1)
    return {"id": project.id, "name": project.name, "environment_id": env.id}


def put_member(db, principal, project_id, user_id, body):
    project = require_admin(db, principal, project_id)
    user = db.scalar(
        select(User).where(
            User.id == user_id,
            User.tenant_id == principal.tenant_id,
            User.status == "active",
        )
    )
    if user is None:
        raise DomainError(404, "NOT_FOUND")
    # Preserve a management path; another admin can change this membership.
    if user_id == principal.user_id and (
        body.role != "admin" or body.status != "active"
    ):
        raise DomainError(409, "SELF_ADMIN_CHANGE")
    member = db.scalar(
        select(Membership).where(
            Membership.project_id == project_id, Membership.user_id == user_id
        )
    )
    if member is None:
        member = Membership(
            tenant_id=project.tenant_id, project_id=project.id, user_id=user_id
        )
        db.add(member)
    member.role, member.status = body.role, body.status
    changed(db, project)
    audit(
        db,
        principal,
        "membership.write",
        user_id,
        True,
        "ALLOWED",
        project_id,
        project.access_revision,
    )
    return {"user_id": user_id, "role": member.role, "status": member.status}


def environment_view(db, principal, project_id):
    require_admin(db, principal, project_id)
    env = db.scalar(select(Environment).where(Environment.project_id == project_id))
    revision = db.scalar(
        select(EnvironmentRevision).where(
            EnvironmentRevision.environment_id == env.id,
            EnvironmentRevision.revision == env.current_revision,
        )
    )
    audit(db, principal, "environment.read", env.id, True, "ALLOWED", project_id)
    return {
        "id": env.id,
        "status": env.status,
        "revision": env.current_revision,
        "config": revision.config,
    }


def put_environment(db, principal, project_id, body):
    project = require_admin(db, principal, project_id)
    env = db.scalar(select(Environment).where(Environment.project_id == project_id))
    if env.status == "archived":
        raise DomainError(409, "ENVIRONMENT_ARCHIVED")
    new_revision = body.expected_revision + 1
    result = db.execute(
        update(Environment)
        .where(
            Environment.id == env.id,
            Environment.current_revision == body.expected_revision,
            Environment.status != "archived",
        )
        .values(current_revision=new_revision, status=body.status)
    )
    if result.rowcount != 1:
        raise DomainError(409, "REVISION_CONFLICT")
    db.add(
        EnvironmentRevision(
            tenant_id=principal.tenant_id,
            project_id=project_id,
            environment_id=env.id,
            revision=new_revision,
            status=body.status,
            config=body.config.model_dump(),
            actor_id=principal.user_id,
            reason=body.reason,
        )
    )
    changed(db, project)
    audit(
        db,
        principal,
        "environment.write",
        env.id,
        True,
        "ALLOWED",
        project_id,
        project.access_revision,
    )
    return {"id": env.id, "revision": new_revision, "status": body.status}


def resource_in_project(db, project_id, resource_id):
    resource = db.scalar(
        select(Resource).where(
            Resource.id == resource_id, Resource.project_id == project_id
        )
    )
    if resource is None:
        raise DomainError(404, "NOT_FOUND")
    return resource


def create_resource(db, principal, project_id, body):
    project = require_admin(db, principal, project_id)
    env = db.scalar(select(Environment).where(Environment.project_id == project_id))
    if env.status == "archived":
        raise DomainError(409, "ENVIRONMENT_ARCHIVED")
    resource = Resource(
        tenant_id=principal.tenant_id,
        project_id=project_id,
        environment_id=env.id,
        **body.model_dump(),
    )
    db.add(resource)
    db.flush()
    changed(db, project)
    audit(
        db,
        principal,
        "resource.create",
        resource.id,
        True,
        "ALLOWED",
        project_id,
        project.access_revision,
    )
    return {
        "id": resource.id,
        "name": resource.name,
        "kind": resource.kind,
        "status": resource.status,
    }


def set_resource_status(db, principal, project_id, resource_id, body):
    project = require_admin(db, principal, project_id)
    resource = resource_in_project(db, project_id, resource_id)
    # Activation means permission to appear in the M1 catalog. Connectors are
    # resolved/validated by M5/M6 before any data execution is possible.
    resource.status = body.status
    changed(db, project)
    audit(
        db,
        principal,
        "resource.status",
        resource_id,
        True,
        "ALLOWED",
        project_id,
        project.access_revision,
    )
    return {"id": resource.id, "status": resource.status}


def put_grant(db, principal, project_id, resource_id, body):
    project = require_admin(db, principal, project_id)
    resource = resource_in_project(db, project_id, resource_id)
    if (resource.kind == "dataset" and body.action == "read") or (
        resource.kind == "knowledge" and body.action in {"query", "view_sql"}
    ):
        raise DomainError(422, "INVALID_ACTION")
    if body.subject_kind == "user":
        member = db.scalar(
            select(Membership).where(
                Membership.project_id == project_id,
                Membership.user_id == body.subject_id,
                Membership.status == "active",
            )
        )
        if member is None:
            raise DomainError(404, "NOT_FOUND")
    grant = db.scalar(
        select(Grant).where(
            Grant.resource_id == resource_id,
            Grant.subject_kind == body.subject_kind,
            Grant.subject_id == body.subject_id,
            Grant.action == body.action,
        )
    )
    if grant is None:
        grant = Grant(
            tenant_id=principal.tenant_id,
            project_id=project_id,
            resource_id=resource_id,
            subject_kind=body.subject_kind,
            subject_id=body.subject_id,
            action=body.action,
            subject_user_id=body.subject_id if body.subject_kind == "user" else None,
        )
        db.add(grant)
    grant.effect = body.effect
    grant.constraints = body.constraints.model_dump()
    grant.expires_at = body.expires_at
    db.flush()
    changed(db, project)
    audit(
        db,
        principal,
        "grant.write",
        grant.id,
        True,
        "ALLOWED",
        project_id,
        project.access_revision,
    )
    return {"id": grant.id, **body.model_dump()}


def delete_grant(db, principal, project_id, resource_id, grant_id):
    project = require_admin(db, principal, project_id)
    resource_in_project(db, project_id, resource_id)
    grant = db.scalar(
        select(Grant).where(Grant.id == grant_id, Grant.resource_id == resource_id)
    )
    if grant is None:
        raise DomainError(404, "NOT_FOUND")
    db.delete(grant)
    changed(db, project)
    audit(
        db,
        principal,
        "grant.delete",
        grant_id,
        True,
        "ALLOWED",
        project_id,
        project.access_revision,
    )


def put_resource(db, principal, project_id, resource_id, body):
    project = require_admin(db, principal, project_id)
    resource = resource_in_project(db, project_id, resource_id)
    if resource.source_version != body.expected_source_version:
        raise DomainError(409, "SOURCE_VERSION_CONFLICT")
    if body.kind != resource.kind:
        raise DomainError(422, "RESOURCE_KIND_IMMUTABLE")
    for key, value in body.model_dump(exclude={"expected_source_version"}).items():
        setattr(resource, key, value)
    changed(db, project)
    audit(
        db,
        principal,
        "resource.write",
        resource.id,
        True,
        "ALLOWED",
        project_id,
        project.access_revision,
    )
    return {
        "id": resource.id,
        "source_version": resource.source_version,
        "status": resource.status,
    }
