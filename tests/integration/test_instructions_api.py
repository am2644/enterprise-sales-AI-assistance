from app.core.db import SessionLocal
from app.instructions.service import InstructionsService, get_active_instructions


def test_instructions_crud_and_active_reload(
    client, auth_headers, admin_conn, clean_phase2_data
):
    sales = auth_headers("sales_tehran")
    analyst = auth_headers("analyst_tehran")

    initial = client.get("/api/v1/instructions", headers=sales)
    assert initial.status_code == 200
    assert initial.json() == {"items": [], "count": 0}

    first = client.post(
        "/api/v1/instructions",
        json={
            "title": "لحن پاسخ",
            "content": "پاسخ‌ها کوتاه و محترمانه باشند.",
            "priority": 10,
        },
        headers=sales,
    )
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert first_body["title"] == "لحن پاسخ"
    assert first_body["content"] == "پاسخ‌ها کوتاه و محترمانه باشند."
    assert first_body["priority"] == 10
    assert first_body["is_active"] is True
    assert first_body["created_at"]
    assert first_body["updated_at"]

    second = client.post(
        "/api/v1/instructions",
        json={
            "title": "قالب اعداد",
            "content": "مبالغ را با جداکننده هزارگان نمایش بده.",
            "priority": 5,
        },
        headers=analyst,
    )
    assert second.status_code == 201, second.text
    second_body = second.json()

    inactive = client.post(
        "/api/v1/instructions",
        json={
            "title": "غیرفعال",
            "content": "نباید در فهرست فعالان دیده شود.",
            "priority": 1,
            "is_active": False,
        },
        headers=sales,
    )
    assert inactive.status_code == 201, inactive.text
    inactive_body = inactive.json()
    assert inactive_body["is_active"] is False

    # Default listing returns only active instructions, priority-ordered.
    active_list = client.get("/api/v1/instructions", headers=analyst)
    assert active_list.status_code == 200
    assert active_list.json()["count"] == 2
    assert [item["id"] for item in active_list.json()["items"]] == [
        second_body["id"],
        first_body["id"],
    ]

    # include_inactive=true lists everything (all authenticated users may read).
    all_list = client.get(
        "/api/v1/instructions",
        params={"include_inactive": "true"},
        headers=sales,
    )
    assert all_list.status_code == 200
    assert all_list.json()["count"] == 3
    assert [item["id"] for item in all_list.json()["items"]] == [
        inactive_body["id"],
        second_body["id"],
        first_body["id"],
    ]

    # Service method reflects changes immediately (no restart needed).
    with SessionLocal() as session:
        active = InstructionsService(session).get_active_instructions()
        assert [item.title for item in active] == ["قالب اعداد", "لحن پاسخ"]
        assert all(item.is_active for item in active)
        helper_active = get_active_instructions(session)
        assert [item.id for item in helper_active] == [item.id for item in active]

    # PATCH edits content/priority and toggles is_active=false.
    patched = client.patch(
        f"/api/v1/instructions/{first_body['id']}",
        json={
            "content": "پاسخ‌ها کوتاه، محترمانه و به زبان فارسی باشند.",
            "priority": 2,
            "is_active": False,
        },
        headers=sales,
    )
    assert patched.status_code == 200, patched.text
    patched_body = patched.json()
    assert patched_body["content"] == "پاسخ‌ها کوتاه، محترمانه و به زبان فارسی باشند."
    assert patched_body["priority"] == 2
    assert patched_body["is_active"] is False
    assert patched_body["updated_at"] >= first_body["updated_at"]

    active_now = client.get("/api/v1/instructions", headers=sales)
    assert [item["id"] for item in active_now.json()["items"]] == [second_body["id"]]

    with SessionLocal() as session:
        active = get_active_instructions(session)
        assert [item.id for item in active] == [second_body["id"]]
        assert active[0].title == "قالب اعداد"

    # Reactivating restores the instruction at its new priority position.
    reactivated = client.patch(
        f"/api/v1/instructions/{first_body['id']}",
        json={"is_active": True},
        headers=sales,
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True
    with SessionLocal() as session:
        assert [item.id for item in get_active_instructions(session)] == [
            first_body["id"],
            second_body["id"],
        ]

    # Partial update of title only leaves other fields intact.
    title_only = client.patch(
        f"/api/v1/instructions/{second_body['id']}",
        json={"title": "قالب نمایش اعداد"},
        headers=analyst,
    )
    assert title_only.status_code == 200
    assert title_only.json()["title"] == "قالب نمایش اعداد"
    assert title_only.json()["content"] == second_body["content"]
    assert title_only.json()["priority"] == second_body["priority"]
    assert title_only.json()["is_active"] is True

    # No hard delete endpoint exists.
    delete = client.delete(
        f"/api/v1/instructions/{first_body['id']}", headers=sales
    )
    assert delete.status_code == 405
    assert admin_conn.execute(
        "SELECT count(*) AS n FROM app.behavioral_instructions"
    ).fetchone()["n"] == 3

    # Missing instruction and null patch fields are rejected.
    missing = client.patch(
        "/api/v1/instructions/999999", json={"title": "x"}, headers=sales
    )
    assert missing.status_code == 404
    null_field = client.patch(
        f"/api/v1/instructions/{second_body['id']}",
        json={"content": None},
        headers=sales,
    )
    assert null_field.status_code == 422


def test_instructions_require_authentication(client, clean_phase2_data):
    assert client.get("/api/v1/instructions").status_code == 401
    assert (
        client.post(
            "/api/v1/instructions", json={"title": "t", "content": "c"}
        ).status_code
        == 401
    )
    assert (
        client.patch("/api/v1/instructions/1", json={"title": "t"}).status_code
        == 401
    )


def test_instruction_payload_validation(client, auth_headers, clean_phase2_data):
    headers = auth_headers("sales_tehran")
    for payload in (
        {"title": "", "content": "c"},
        {"title": "   ", "content": "c"},
        {"title": "t", "content": ""},
        {"title": "t", "content": "  "},
        {"title": "t", "content": "c", "priority": 1.5},
        {"title": "t", "content": "c", "is_active": "yes"},
        {"title": "t", "content": "c", "unexpected": 1},
    ):
        response = client.post(
            "/api/v1/instructions", json=payload, headers=headers
        )
        assert response.status_code == 422, payload


def test_instructions_visible_to_all_authenticated_users(
    client, auth_headers, clean_phase2_data
):
    sales = auth_headers("sales_tehran")
    created = client.post(
        "/api/v1/instructions",
        json={"title": "قاعده نمایشی", "content": "فقط سبک ارائه.", "priority": 50},
        headers=sales,
    )
    assert created.status_code == 201
    for username in ("sales_tehran", "analyst_tehran", "sales_isfahan"):
        response = client.get(
            "/api/v1/instructions", headers=auth_headers(username)
        )
        assert response.status_code == 200
        assert response.json()["count"] == 1
        assert response.json()["items"][0]["id"] == created.json()["id"]
