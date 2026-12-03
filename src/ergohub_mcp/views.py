"""Whitelisted views of ErgoHub responses.

Some ErgoHub endpoints return full JPA entities, including the client's
User row with its password hash. Nothing from the API reaches the model
unless it passes through one of these functions.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

GREECE = ZoneInfo("Europe/Athens")


def _pick(src: dict[str, Any], **fields: str) -> dict[str, Any]:
    """Copy src[source_key] to out[out_key] for each out_key=source_key."""
    return {out: src.get(key) for out, key in fields.items()}


def _greek_time(instant: str | None) -> str | None:
    """A backend instant (UTC) as ISO-8601 in Greek time, offset included."""
    if not instant:
        return instant
    parsed = datetime.fromisoformat(instant.replace("Z", "+00:00"))
    return parsed.astimezone(GREECE).isoformat(timespec="seconds")


def _names(src: dict[str, Any], **fields: str) -> dict[str, Any]:
    """Like _pick, for people's display names: left out when the API does not send them."""
    return {out: src[key] for out, key in fields.items() if src.get(key)}


def user(u: dict[str, Any]) -> dict[str, Any]:
    return _pick(u, id="id", username="username", email="email", role="role", verified="verified") | _names(
        u, display_name="displayName"
    )


def project(p: dict[str, Any]) -> dict[str, Any]:
    """Accepts ProjectResponseDTO, PostProjectDTO or the raw Project entity."""
    client = p.get("client")
    freelancer = p.get("freelancer")
    return {
        "id": p.get("id"),
        "title": p.get("title"),
        "description": p.get("description"),
        "budget": p.get("budget"),
        "deadline": p.get("deadline"),
        "status": p.get("projectStatus"),
        "status_reason": p.get("statusReason"),
        "client": p.get("client_username")
        or p.get("clientUsername")
        or (client.get("username") if isinstance(client, dict) else None),
        "freelancer": p.get("freelancerUsername")
        or (freelancer.get("username") if isinstance(freelancer, dict) else None),
        "posted_at": _greek_time(p.get("posted_at")) or p.get("created_at") or p.get("createdAt"),
    } | _names(p, client_name="clientName", freelancer_name="freelancerName")


def application(a: dict[str, Any]) -> dict[str, Any]:
    return (
        _pick(
            a,
            id="id",
            project_id="project_id",
            project_title="projectTitle",
            freelancer="freelancer",
            status="applicationStatus",
            cover_letter="cover_letter",
        )
        | {"applied_at": _greek_time(a.get("created_at")), "has_cv": bool(a.get("cvFilePath"))}
        | _names(a, freelancer_name="freelancerName")
    )


def notification(n: dict[str, Any]) -> dict[str, Any]:
    return _pick(n, id="id", message="message", type="type", read="read", at="timestamp")


def report(r: dict[str, Any]) -> dict[str, Any]:
    return _pick(
        r,
        id="id",
        project_title="projectTitle",
        reporter="reporterUsername",
        description="description",
        status="status",
        created_at="createdAt",
        admin_response="adminResponse",
    ) | _names(r, reporter_name="reporterName")


def message(m: dict[str, Any]) -> dict[str, Any]:
    view = _pick(m, id="id", sender="sender", content="content", at="timestamp") | _names(m, sender_name="senderName")
    # Only the file's name: its content never reaches the model.
    return view | ({"attachment_name": m["attachment"]["name"]} if m.get("attachment") else {})


def conversation(c: dict[str, Any]) -> dict[str, Any]:
    return _pick(
        c,
        project_id="projectId",
        project_title="projectTitle",
        freelancer="freelancerUsername",
        counterpart="counterpartUsername",
        last_message="lastMessage",
        last_message_at="lastMessageAt",
        can_send="canSend",
        read_only_reason="sendBlock",
    ) | _names(c, counterpart_name="counterpartName", last_attachment_name="lastAttachmentName")


def review(r: dict[str, Any]) -> dict[str, Any]:
    return _pick(
        r,
        id="id",
        project_id="projectId",
        project_title="projectTitle",
        author="authorUsername",
        target="targetUsername",
        rating="rating",
        comment="comment",
        created_at="createdAt",
    ) | _names(r, author_name="authorName", target_name="targetName")


def freelancer_card(f: dict[str, Any]) -> dict[str, Any]:
    return {
        k: f.get(k)
        for k in ("username", "displayName", "title", "city", "hourlyRate", "averageRating", "reviewCount", "skills")
        if k in f
    }


def knowledge_result(r: dict[str, Any]) -> dict[str, Any]:
    """One passage of ErgoHub's own texts. Only policy clauses have a section to cite by number."""
    section = {"section": r.get("clauseId")} if r.get("kind") == "policy" else {}
    return {"kind": r.get("kind"), **section, "title": r.get("title"), "text": r.get("text")}


def assistant_action(a: dict[str, Any]) -> dict[str, Any]:
    """One row of the user's assistant history; long param values (texts) are left out."""
    params = a.get("params")
    if isinstance(params, dict):
        params = {k: v for k, v in params.items() if not (isinstance(v, str) and len(v) > 200)}
    return _pick(
        a,
        tool="tool",
        title="title",
        status="status",
        result_summary="resultSummary",
        entities="resultEntities",
    ) | {
        "created_at": _greek_time(a.get("createdAt")),
        "decided_at": _greek_time(a.get("decidedAt")),
        "params": params,
    }
