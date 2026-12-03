"""Tool-level tests: each tool must call the current backend path and shape its output."""

import gc
import weakref
from types import SimpleNamespace

import httpx
import pytest
import respx
from mcp.server.mcpserver.exceptions import ToolError

from ergohub_mcp import server, views
from tests.test_client import BASE, make_jwt


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ERGOHUB_API_URL", BASE)
    yield


def ctx(role="CLIENT", sub="anna"):
    return SimpleNamespace(headers={"authorization": f"Bearer {make_jwt(sub, role)}"})


@respx.mock
async def test_get_project_uses_secure_detail_endpoint():
    route = respx.get(f"{BASE}/api/project/id/7").respond(
        200,
        json={
            "id": 7,
            "title": "Site",
            "description": "d",
            "budget": 100.0,
            "deadline": "2030-01-01",
            "clientUsername": "anna",
            "freelancerUsername": "nikos",
            "projectStatus": "IN_PROGRESS",
            "createdAt": "2026-01-01T10:00:00",
        },
    )
    p = await server.get_project(ctx(), 7)
    assert route.called
    assert (p["client"], p["freelancer"], p["status"]) == ("anna", "nikos", "IN_PROGRESS")


@respx.mock
async def test_get_project_forbidden_is_a_tool_error():
    respx.get(f"{BASE}/api/project/id/7").respond(403)
    with pytest.raises(Exception, match="403|not allowed|permission|role"):
        await server.get_project(ctx(), 7)


@respx.mock
async def test_my_applications_uses_me_path():
    route = respx.get(f"{BASE}/api/me/applications").respond(
        200,
        json=[
            {
                "id": 1,
                "project_id": 7,
                "projectTitle": "Site",
                "freelancer": "nikos",
                "applicationStatus": "WAITING",
                "cover_letter": "x",
                "created_at": "2026-11-26T22:30:00Z",
            }
        ],
    )
    out = await server.my_applications(ctx("FREELANCER", "nikos"))
    assert route.called and out[0]["status"] == "WAITING"
    assert out[0]["applied_at"] == "2026-11-27T00:30:00+02:00"


@respx.mock
async def test_applications_to_my_projects_filters():
    respx.get(f"{BASE}/api/me/project-applications").respond(
        200,
        json=[
            {"id": 1, "project_id": 7, "applicationStatus": "WAITING"},
            {"id": 2, "project_id": 8, "applicationStatus": "WAITING"},
        ],
    )
    out = await server.applications_to_my_projects(ctx(), project_id=8)
    assert [a["id"] for a in out] == [2]


@respx.mock
async def test_apply_posts_json_cover_letter():
    route = respx.post(f"{BASE}/api/projects/7/applications").respond(
        201, json={"id": 3, "project_id": 7, "applicationStatus": "WAITING"}
    )
    await server.apply_to_project(ctx("FREELANCER", "nikos"), 7, "I fit this project very well.")
    assert route.calls.last.request.read() == b'{"coverLetter":"I fit this project very well."}'


@respx.mock
async def test_list_conversations():
    respx.get(f"{BASE}/api/conversations").respond(
        200,
        json=[
            {
                "projectId": 7,
                "projectTitle": "Site",
                "counterpartUsername": "nikos",
                "freelancerUsername": "nikos",
                "canSend": False,
                "sendBlock": "APPLICATION_REJECTED",
                "lastMessage": "hi",
                "lastMessageAt": "t",
            }
        ],
    )
    out = await server.list_conversations(ctx())
    assert out == [
        {
            "project_id": 7,
            "project_title": "Site",
            "freelancer": "nikos",
            "counterpart": "nikos",
            "last_message": "hi",
            "last_message_at": "t",
            "can_send": False,
            "read_only_reason": "APPLICATION_REJECTED",
        }
    ]


@respx.mock
async def test_chat_tools_name_the_conversation_only_when_asked():
    read = respx.get(f"{BASE}/api/chat/7/messages").respond(200, json=[])
    send = respx.post(f"{BASE}/api/chat/7/send").respond(200, json={"id": 1, "sender": "anna", "content": "hi"})

    await server.read_project_chat(ctx(), 7)
    await server.send_project_message(ctx(), 7, "hi")
    assert read.calls.last.request.url.query == send.calls.last.request.url.query == b""

    await server.read_project_chat(ctx(), 7, freelancer="eleni p")
    await server.send_project_message(ctx(), 7, "hi", freelancer="eleni p")
    assert read.calls.last.request.url.params["freelancer"] == "eleni p"
    assert send.calls.last.request.url.params["freelancer"] == "eleni p"


@respx.mock
async def test_review_counterpart_posts_rating():
    route = respx.post(f"{BASE}/api/projects/7/reviews").respond(
        201,
        json={
            "id": 1,
            "projectId": 7,
            "authorUsername": "anna",
            "targetUsername": "nikos",
            "rating": 5,
            "comment": "great",
        },
    )
    out = await server.review_counterpart(ctx(), 7, 5, "great")
    assert route.called and out["target"] == "nikos" and out["rating"] == 5


@respx.mock
async def test_project_reviews_and_my_reviews():
    respx.get(f"{BASE}/api/projects/7/reviews").respond(200, json=[{"id": 1, "rating": 4}])
    respx.get(f"{BASE}/api/me/reviews").respond(200, json=[{"id": 2, "rating": 5}])
    assert (await server.project_reviews(ctx(), 7))[0]["rating"] == 4
    assert (await server.my_reviews(ctx()))[0]["rating"] == 5


@respx.mock
async def test_search_freelancers_public_directory():
    route = respx.get(url__regex=rf"{BASE}/api/public/freelancers.*").respond(
        200,
        json={
            "items": [
                {
                    "username": "nikos",
                    "displayName": "Nikos",
                    "averageRating": 4.5,
                    "reviewCount": 2,
                    "email": "leak@x.gr",
                }
            ]
        },
    )
    out = await server.search_freelancers(ctx(), q="react", city="Athens")
    assert "q=react" in str(route.calls.last.request.url)
    assert out[0]["username"] == "nikos" and "email" not in out[0]


ACTION = {
    "id": "a1",
    "conversationId": "c1",
    "messageSeq": 2,
    "tool": "post_project",
    "title": "Δημοσίευση project",
    "params": {"title": "Site", "description": "x" * 500, "budget": 100},
    "display": {"secret": "ui"},
    "status": "CONFIRMED",
    "createdAt": "2026-11-26T10:00:00Z",
    "expiresAt": "2026-11-26T10:30:00Z",
    "decidedAt": "2026-11-26T10:01:00Z",
    "resultSummary": "Created project 9",
    "resultEntities": [{"type": "project", "id": 9}],
}


@respx.mock
async def test_my_assistant_actions_calls_backend_with_since():
    route = respx.get(f"{BASE}/api/assistant/actions").respond(200, json=[ACTION])
    out = await server.my_assistant_actions(ctx(), since="2026-11-25T00:00:00Z", limit=5)
    req = route.calls.last.request
    assert req.url.params["since"] == "2026-11-25T00:00:00Z" and req.url.params["limit"] == "5"
    row = out[0]
    assert set(row) == {"tool", "title", "status", "created_at", "decided_at", "result_summary", "entities", "params"}
    assert row["status"] == "CONFIRMED" and row["entities"] == [{"type": "project", "id": 9}]
    assert row["params"] == {"title": "Site", "budget": 100}  # the 500-char description is left out
    assert "display" not in row and "id" not in row


@respx.mock
@pytest.mark.parametrize(
    "utc, greek",
    [
        ("2026-11-26T10:00:00Z", "2026-11-26T12:00:00+02:00"),  # winter time
        ("2026-07-15T22:30:05.123456Z", "2026-07-16T01:30:05+03:00"),  # summer time, next day
        (None, None),  # still pending
    ],
)
async def test_assistant_action_times_are_greek_time(utc, greek):
    respx.get(f"{BASE}/api/assistant/actions").respond(200, json=[ACTION | {"createdAt": utc, "decidedAt": utc}])
    row = (await server.my_assistant_actions(ctx()))[0]
    assert (row["created_at"], row["decided_at"]) == (greek, greek)


@respx.mock
async def test_limit_bounds():
    route = respx.get(f"{BASE}/api/assistant/actions").respond(200, json=[])
    await server.my_assistant_actions(ctx(), limit=500)
    assert route.calls.last.request.url.params["limit"] == "50"
    await server.my_assistant_actions(ctx(), limit=0)
    assert route.calls.last.request.url.params["limit"] == "1"
    assert "since" not in route.calls.last.request.url.params


async def test_bad_since_is_a_tool_error():
    with pytest.raises(Exception, match="since"):
        await server.my_assistant_actions(ctx(), since="yesterday")


@respx.mock
async def test_review_project_sends_the_required_reason():
    put = respx.put(f"{BASE}/api/project/7/approve").respond(200, json={})
    respx.get(f"{BASE}/api/project/id/7").respond(
        200,
        json={
            "id": 7,
            "title": "Site",
            "description": "d",
            "budget": 100.0,
            "deadline": "2030-01-01",
            "clientUsername": "anna",
            "projectStatus": "OPEN",
            "createdAt": "2026-01-01T10:00:00",
        },
    )
    await server.review_project(ctx("ADMIN", "root"), 7, "approve", "Looks fine")
    assert put.calls.last.request.read() == b'{"reason":"Looks fine"}'


@respx.mock
async def test_set_user_approval_sends_verified_and_reason():
    put = respx.put(f"{BASE}/api/user/maria/verify").respond(200, json={})
    out = await server.set_user_approval(ctx("ADMIN", "root"), "maria", "Documents checked", True)
    assert out == {"username": "maria", "approved": True}
    assert put.calls.last.request.read() == b'{"verified":true,"reason":"Documents checked"}'


def test_project_posted_at_is_in_greek_time():
    out = views.project({"id": 7, "posted_at": "2026-11-26T22:30:00Z"})
    assert out["posted_at"] == "2026-11-27T00:30:00+02:00"


@respx.mock
async def test_my_projects_shows_why_a_project_was_denied():
    respx.get(f"{BASE}/api/project/my-projects").respond(
        200, json=[{"id": 7, "title": "Site", "projectStatus": "DENIED", "statusReason": "Too vague"}]
    )
    out = await server.my_projects(ctx())
    assert out[0]["status_reason"] == "Too vague"


@respx.mock
async def test_conflict_tells_why():
    respx.post(f"{BASE}/api/projects/7/applications").respond(
        409, json={"status": 409, "code": "APPLICATION_DUPLICATE", "detail": "You have already applied to this project"}
    )
    with pytest.raises(Exception, match=r"409.*APPLICATION_DUPLICATE: You have already applied"):
        await server.apply_to_project(ctx("FREELANCER", "nikos"), 7, "I fit this project very well.")


@respx.mock
async def test_search_knowledge_posts_only_the_query():
    route = respx.post(f"{BASE}/api/knowledge/search").respond(
        200,
        json={
            "outcome": "ok",
            "asOf": "2026-12-01",
            "results": [
                {
                    "kind": "policy",
                    "slug": "reviews",
                    "version": 1,
                    "clauseId": "REV-1.1",
                    "title": "Reviews",
                    "text": "...",
                    "url": None,
                    "score": 0.71,
                }
            ],
        },
    )
    out = await server.search_knowledge(ctx("FREELANCER", "nikos"), "  how are reviews published?  ")
    assert route.calls.last.request.read() == b'{"query":"how are reviews published?"}'
    assert out["outcome"] == "ok" and out["as_of"] == "2026-12-01"
    assert out["results"] == [{"kind": "policy", "section": "REV-1.1", "title": "Reviews", "text": "..."}]


@respx.mock
async def test_search_knowledge_unavailable_is_a_tool_error():
    respx.post(f"{BASE}/api/knowledge/search").respond(503, json={"code": "KNOWLEDGE_UNAVAILABLE"})
    with pytest.raises(Exception, match="503|unavailable|KNOWLEDGE"):
        await server.search_knowledge(ctx(), "how do I apply?")


@respx.mock
async def test_whoami_rejects_a_token_the_backend_refuses():
    respx.get(f"{BASE}/api/session").respond(401)
    with pytest.raises(Exception, match="401"):
        await server.whoami(ctx("ADMIN", "victim"))


@respx.mock
async def test_whoami_answers_only_after_the_backend_accepted_the_token():
    route = respx.get(f"{BASE}/api/session").respond(200, json={"idleTimeoutSeconds": 1800, "expiresInSeconds": 1700})
    me = await server.whoami(ctx("FREELANCER", "nikos"))
    assert route.called
    assert (me["username"], me["role"]) == ("nikos", "FREELANCER")


def test_bearer_token_sessions_are_not_retained():
    ref = weakref.ref(server._client(ctx()))
    gc.collect()
    assert ref() is None


def test_bearer_token_sessions_share_one_connection_pool():
    assert server._client(ctx(sub="anna"))._http is server._client(ctx(sub="nikos"))._http


@respx.mock
async def test_shared_pool_never_replays_cookies_between_users():
    route = respx.get(f"{BASE}/api/notifications").mock(
        side_effect=[
            httpx.Response(200, json=[], headers={"set-cookie": "sid=anna; Path=/"}),
            httpx.Response(200, json=[]),
        ]
    )
    await server.list_notifications(ctx(sub="anna"))
    await server.list_notifications(ctx(sub="nikos"))
    assert "cookie" not in route.calls.last.request.headers


@pytest.mark.parametrize("username", [".", "..", "..."])
@respx.mock
async def test_set_user_approval_refuses_a_username_of_only_dots(username):
    put = respx.put(url__regex=rf"^{BASE}/api/.*").respond(200, json={})
    with pytest.raises(ToolError, match="only of dots"):
        await server.set_user_approval(ctx("ADMIN", "root"), username, "Checked", True)
    assert not put.called


@respx.mock
async def test_set_user_approval_keeps_the_username_inside_its_path_segment():
    put = respx.put(url__regex=rf"^{BASE}/api/.*").respond(200, json={})
    await server.set_user_approval(ctx("ADMIN", "root"), "../project/7/approve?x=", "Checked", True)
    await server.set_user_approval(ctx("ADMIN", "root"), "Μαρία Κ.", "Checked", True)
    paths = [c.request.url.raw_path.decode() for c in put.calls]
    assert paths == [
        "/api/user/..%2Fproject%2F7%2Fapprove%3Fx%3D/verify",
        "/api/user/%CE%9C%CE%B1%CF%81%CE%AF%CE%B1%20%CE%9A./verify",
    ]


@respx.mock
async def test_chat_views_name_a_message_file():
    file = {"name": "brief.pdf", "type": "application/pdf", "size": 10}
    respx.get(f"{BASE}/api/chat/7/messages").respond(
        200, json=[{"id": 1, "sender": "anna", "content": "", "attachment": file}]
    )
    respx.get(f"{BASE}/api/conversations").respond(
        200, json=[{"projectId": 7, "lastMessage": "", "lastAttachmentName": "brief.pdf"}]
    )
    assert (await server.read_project_chat(ctx(), 7))[0]["attachment_name"] == "brief.pdf"
    assert (await server.list_conversations(ctx()))[0]["last_attachment_name"] == "brief.pdf"
