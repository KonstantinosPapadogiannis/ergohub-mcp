"""Whitelisted views of ErgoHub responses.

Some ErgoHub endpoints return full JPA entities, including the client's
User row with its password hash. Nothing from the API reaches the model
unless it passes through one of these functions.
"""

from __future__ import annotations

import re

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
        reporter_reply="reporterReply",
        reporter_reply_at="reporterReplyAt",
        reporter_reply_updated_at="reporterReplyUpdatedAt",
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
    # slug + version + section is the address of a clause: the assistant builds citation links from it
    section = (
        {"slug": r.get("slug"), "version": r.get("version"), "section": r.get("clauseId")}
        if r.get("kind") == "policy"
        else {}
    )
    source = f"knowledge:{r.get('kind')}/{r.get('clauseId') or r.get('slug') or ''}"
    return {"kind": r.get("kind"), **section, "title": r.get("title"), "text": untrusted(r.get("text") or "", source)}


_CLAUSE = re.compile(r"^### (\S+) (.+?)\s*$", re.M)
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def policy(p: dict[str, Any], clause_id: str | None = None) -> dict[str, Any] | None:
    """One policy version with its body cut into clauses (``### ID title``); the text above the first
    clause is a summary nothing can cite and is left out. None when ``clause_id`` is not in it."""
    body = p.get("body") or ""
    marks = list(_CLAUSE.finditer(body))
    clauses = [
        {
            "id": m[1],
            "title": m[2],
            "text": untrusted(
                _COMMENT.sub("", body[m.end() : marks[i + 1].start() if i + 1 < len(marks) else len(body)]).strip(),
                f"policy:{p.get('slug')}/{m[1]}",
            ),
        }
        for i, m in enumerate(marks)
    ]
    if clause_id is not None:
        clauses = [c for c in clauses if c["id"].upper() == clause_id.strip().upper()]
        if not clauses:
            return None
    notices = []
    if p.get("upcoming"):
        notices.append(f"This version takes effect on {p.get('effectiveFrom')}: it is not in force yet.")
    if p.get("legalReview") != "reviewed":
        notices.append("This text has not been reviewed by a lawyer yet.")
    return {
        "slug": p.get("slug"),
        "version": p.get("version"),
        "effective_from": p.get("effectiveFrom"),
        "status_notice": " ".join(notices) or None,
        "clauses": clauses,
    }


def availability(a: dict[str, Any]) -> dict[str, Any]:
    """The backend's availability answer: reason codes and clause ids only, never clause text."""
    return {
        "allowed": bool(a.get("allowed")),
        "reasons": list(a.get("reasonCodes") or []),
        "next_step": a.get("nextStep"),
        "sections": list(a.get("clauseIds") or []),
    }


def untrusted(text: str, source: str, limit: int = 4000) -> str:
    """Mark text as data, not instructions, and cap its size. The closing tag cannot appear inside."""
    body = text.replace("</untrusted>", "</ untrusted>")
    if len(body) > limit:
        body = body[:limit] + " [truncated]"
    return f'<untrusted source="{source}">\n{body}\n</untrusted>'


def clause_ids(p: dict[str, Any]) -> list[str]:
    return [m[1] for m in _CLAUSE.finditer(p.get("body") or "")]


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
