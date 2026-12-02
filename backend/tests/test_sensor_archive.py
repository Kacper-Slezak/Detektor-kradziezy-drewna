"""POST /sensors/{id}/archive: wycofanie czujnika na stałe, tylko admin, bez powrotu."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import Alarm, Message, Release, Sensor
from tests.conftest import SENSOR_ID
from tests.test_ingest import ALARM, HEARTBEAT
from tests.test_ingest import post as ingest
from tests.utils import auth

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
REASON = "Płytka zniszczona przy zrywce"


@pytest.fixture
async def admin_headers(client, make_user):
    await make_user("admin", role="admin")
    return await auth(client, "admin")


def alarm(status="new") -> Alarm:
    return Alarm(
        sensor_id=SENSOR_ID,
        started_at=NOW,
        last_frame_at=NOW,
        event_type=1,
        sources=["microphone"],
        confidence=87,
        duration_s=40,
        energy=180,
        status=status,
    )


async def add(session_maker, *rows):
    async with session_maker() as s:
        s.add_all(rows)
        await s.commit()


async def archive(client, headers, sensor_id=SENSOR_ID, reason=REASON):
    return await client.post(
        f"/api/v1/sensors/{sensor_id}/archive", json={"reason": reason}, headers=headers
    )


async def test_archiwizacja_ustawia_pola_i_wylacza(client, admin_headers, session_maker):
    r = await archive(client, admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "archived"
    assert body["active"] is False
    assert body["archived_by"] == "admin"
    assert body["archive_reason"] == REASON
    assert body["archived_at"] is not None
    async with session_maker() as s:
        sensor = await s.get(Sensor, SENSOR_ID)
        assert sensor.archived_at is not None and not sensor.active


async def test_tylko_admin(client, make_user):
    await make_user("blazej", role="forester")
    r = await archive(client, await auth(client, "blazej"))
    assert r.status_code == 403


async def test_pusty_powod_422(client, admin_headers):
    assert (await archive(client, admin_headers, reason="   ")).status_code == 422


async def test_nieznany_czujnik_404(client, admin_headers):
    r = await archive(client, admin_headers, sensor_id="70B3D57ED0009999")
    assert r.status_code == 404


async def test_alarm_bez_odpowiedzi_blokuje(client, admin_headers, session_maker):
    await add(session_maker, alarm())
    r = await archive(client, admin_headers)
    assert r.status_code == 409
    assert "bez odpowiedzi" in r.json()["detail"]


async def test_obsluzony_alarm_nie_blokuje(client, admin_headers, session_maker):
    await add(session_maker, alarm(status="theft"))
    assert (await archive(client, admin_headers)).status_code == 200


async def test_drugi_raz_409(client, admin_headers):
    await archive(client, admin_headers)
    assert (await archive(client, admin_headers)).status_code == 409


async def test_bez_powrotu_edycja_montaz_wydanie(client, admin_headers):
    await archive(client, admin_headers)
    url = f"/api/v1/sensors/{SENSOR_ID}"
    r = await client.patch(url, json={"active": True}, headers=admin_headers)
    assert r.status_code == 409
    r = await client.put(
        f"{url}/mount", json={"name": "X", "lat": 50.0, "lon": 20.0}, headers=admin_headers
    )
    assert r.status_code == 409
    r = await client.post(f"{url}/releases", json={}, headers=admin_headers)
    assert r.status_code == 409
    # ponowne dodanie tego samego DevEUI też nie przywraca
    r = await client.post(
        "/api/v1/sensors", json={"id": SENSOR_ID, "range_id": 1}, headers=admin_headers
    )
    assert r.status_code == 409
    assert "zarchiwizowany" in r.json()["detail"]


async def test_lista_domyslnie_bez_archiwum(client, admin_headers):
    await archive(client, admin_headers)
    r = await client.get("/api/v1/sensors", headers=admin_headers)
    assert [s["id"] for s in r.json()] == []
    r = await client.get("/api/v1/sensors?archived=true", headers=admin_headers)
    assert [s["id"] for s in r.json()] == [SENSOR_ID]
    # szczegóły z historią dalej dostępne
    r = await client.get(f"/api/v1/sensors/{SENSOR_ID}", headers=admin_headers)
    assert r.status_code == 200 and r.json()["state"] == "archived"


async def test_ramki_odrzucane_410(client, admin_headers, session_maker):
    await archive(client, admin_headers)
    for payload in (HEARTBEAT, ALARM):
        r = await ingest(client, payload)
        assert r.status_code == 410
    async with session_maker() as s:
        assert await s.scalar(select(func.count()).select_from(Message)) == 0
        assert await s.scalar(select(func.count()).select_from(Alarm)) == 0
        assert (await s.get(Sensor, SENSOR_ID)).last_seen is None


async def test_historia_zostaje(client, admin_headers, session_maker):
    await add(
        session_maker,
        alarm(status="false_alarm"),
        Release(sensor_id=SENSOR_ID, starts_at=NOW, ends_at=NOW + timedelta(hours=4)),
    )
    await archive(client, admin_headers)
    r = await client.get(f"/api/v1/sensors/{SENSOR_ID}", headers=admin_headers)
    assert len(r.json()["recent_alarms"]) == 1
    assert len(r.json()["recent_releases"]) == 1


async def test_archiwizacja_konczy_trwajace_wydanie(client, admin_headers, session_maker):
    now = datetime.now(UTC)
    await add(
        session_maker,
        Release(sensor_id=SENSOR_ID, starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=3)),
    )
    await archive(client, admin_headers)
    async with session_maker() as s:
        release = (await s.scalars(select(Release))).one()
        assert release.ends_at.replace(tzinfo=UTC) <= datetime.now(UTC)
        assert release.end_notified is True


async def test_filtr_stanu_archived_zwraca_zarchiwizowane(client, admin_headers):
    await archive(client, admin_headers)
    r = await client.get("/api/v1/sensors?state=archived", headers=admin_headers)
    assert [s["id"] for s in r.json()] == [SENSOR_ID]
