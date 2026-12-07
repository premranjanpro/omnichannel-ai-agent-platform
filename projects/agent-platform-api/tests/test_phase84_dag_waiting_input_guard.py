"""Regression tests for _handle_dag_turn WAITING_INPUT confirmation guard & LLM fallback extraction."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from app.database.models import Agent, AgentExecutionRun, AgentExecutionStep, Conversation, Tenant
from app.orchestration.runtime import CanonicalMessage, _handle_dag_turn


@pytest.mark.asyncio
async def test_waiting_input_does_not_accept_yes_as_missing_field(test_session_factory):
    async with test_session_factory() as db_session:
        await _run_test_yes_guard(db_session)


async def _run_test_yes_guard(db_session):
    tenant = Tenant(name="Guard Test Co", slug=f"guard-{uuid4().hex[:6]}")
    db_session.add(tenant)
    await db_session.flush()

    agent = Agent(tenant_id=tenant.id, name="Booking Agent", slug=f"booking-{uuid4().hex[:6]}", public_slug=f"pub-{uuid4().hex[:6]}", system_prompt="Book rides", llm_provider="mock", llm_model="mock-v1")
    db_session.add(agent)
    await db_session.flush()

    convo = Conversation(tenant_id=tenant.id, agent_id=agent.id, channel="web", external_user_id="u1")
    db_session.add(convo)
    await db_session.flush()

    run = AgentExecutionRun(
        tenant_id=tenant.id,
        agent_id=agent.id,
        conversation_id=convo.id,
        status="WAITING_INPUT",
        user_request="book a ride to airport",
        context_json={
            "needs_clarification": True,
            "missing_arguments": {"book_ride": ["pickup_location"]},
            "drop_location": "airport",
        },
        final_response="Please share your pickup_location.",
    )
    db_session.add(run)
    await db_session.flush()

    step = AgentExecutionStep(
        run_id=run.id,
        tenant_id=tenant.id,
        step_key="step_1",
        step_order=1,
        title="Book Ride",
        tool_name="book_ride",
        status="PENDING",
        input_json={"drop_location": "airport"},
    )
    db_session.add(step)
    await db_session.commit()

    binding = SimpleNamespace(
        spec=SimpleNamespace(
            parameters_schema={
                "type": "object",
                "properties": {
                    "pickup_location": {"type": "string"},
                    "drop_location": {"type": "string"},
                },
                "required": ["pickup_location", "drop_location"],
            }
        )
    )

    msg = CanonicalMessage(
        tenant_id=tenant.id,
        agent_id=agent.id,
        channel="web",
        external_user_id="u1",
        text="Yes",
    )

    handled, reply = await _handle_dag_turn(
        db_session,
        msg=msg,
        agent=agent,
        conversation_id=convo.id,
        tool_bindings={"book_ride": binding},
        customer_profile=None,
        history_user_texts=[],
        is_dry_run=False,
        actions_performed=[],
    )

    assert handled is True
    assert "pickup_location" in reply
    await db_session.refresh(run)
    await db_session.refresh(step)
    assert run.status == "WAITING_INPUT"
    assert "pickup_location" not in (run.context_json or {})
    assert "pickup_location" not in (step.input_json or {})


@pytest.mark.asyncio
async def test_waiting_input_uses_llm_fallback_for_hinglish_clarification(test_session_factory):
    async with test_session_factory() as db_session:
        await _run_test_hinglish_fallback(db_session)


async def _run_test_hinglish_fallback(db_session):
    tenant = Tenant(name="Hinglish Test Co", slug=f"hinglish-{uuid4().hex[:6]}")
    db_session.add(tenant)
    await db_session.flush()

    agent = Agent(tenant_id=tenant.id, name="Booking Agent", slug=f"booking-{uuid4().hex[:6]}", public_slug=f"pub-{uuid4().hex[:6]}", system_prompt="Book rides", llm_provider="mock", llm_model="mock-v1")
    db_session.add(agent)
    await db_session.flush()

    convo = Conversation(tenant_id=tenant.id, agent_id=agent.id, channel="web", external_user_id="u2")
    db_session.add(convo)
    await db_session.flush()

    run = AgentExecutionRun(
        tenant_id=tenant.id,
        agent_id=agent.id,
        conversation_id=convo.id,
        status="WAITING_INPUT",
        user_request="book a ride to airport",
        context_json={
            "needs_clarification": True,
            "missing_arguments": {"book_ride": ["pickup_location"]},
            "drop_location": "airport",
        },
        final_response="Please share your pickup_location.",
    )
    db_session.add(run)
    await db_session.flush()

    step = AgentExecutionStep(
        run_id=run.id,
        tenant_id=tenant.id,
        step_key="step_1",
        step_order=1,
        title="Book Ride",
        tool_name="book_ride",
        status="PENDING",
        input_json={"drop_location": "airport"},
    )
    db_session.add(step)
    await db_session.commit()

    binding = SimpleNamespace(
        spec=SimpleNamespace(
            parameters_schema={
                "type": "object",
                "properties": {
                    "pickup_location": {"type": "string"},
                    "drop_location": {"type": "string"},
                },
                "required": ["pickup_location", "drop_location"],
            }
        )
    )

    msg = CanonicalMessage(
        tenant_id=tenant.id,
        agent_id=agent.id,
        channel="web",
        external_user_id="u2",
        text="kal subah Indiranagar 100ft road se utha lena",
    )

    mock_extract = AsyncMock(return_value={"pickup_location": "Indiranagar 100ft road"})
    mock_resume = AsyncMock(side_effect=lambda db, run, approve_waiting=False: run)

    with (
        patch("app.orchestration.planner.extract_entities_with_llm_fallback", mock_extract),
        patch("app.orchestration.planner.resume_orchestration_run", mock_resume),
    ):
        handled, _reply = await _handle_dag_turn(
            db_session,
            msg=msg,
            agent=agent,
            conversation_id=convo.id,
            tool_bindings={"book_ride": binding},
            customer_profile=None,
            history_user_texts=[],
            is_dry_run=False,
            actions_performed=[],
        )

    assert handled is True
    mock_extract.assert_awaited_once()
    call_kwargs = mock_extract.await_args.kwargs
    assert "book_ride" in call_kwargs["tool_schemas"]
    mock_resume.assert_awaited_once()
    await db_session.refresh(step)
    assert step.input_json["pickup_location"] == "Indiranagar 100ft road"


@pytest.mark.asyncio
async def test_stub_reasoning_only_dag_does_not_swallow_turn(test_session_factory):
    """Reasoning-only DAG stub must hand back control to the real LLM tool loop."""
    async with test_session_factory() as db_session:
        tenant = Tenant(name="Multi Co", slug=f"multi-{uuid4().hex[:6]}")
        db_session.add(tenant)
        await db_session.flush()
        agent = Agent(
            tenant_id=tenant.id,
            name="Assistant",
            slug=f"assist-{uuid4().hex[:6]}",
            public_slug=f"pub-{uuid4().hex[:6]}",
            system_prompt="Help user",
            llm_provider="mock",
            llm_model="mock-v1",
        )
        db_session.add(agent)
        await db_session.flush()
        convo = Conversation(tenant_id=tenant.id, agent_id=agent.id, channel="web_public", external_user_id="u1")
        db_session.add(convo)
        await db_session.flush()

        stub_run = AgentExecutionRun(
            tenant_id=tenant.id,
            agent_id=agent.id,
            conversation_id=convo.id,
            channel="web_public",
            intent="compound_multi_step",
            user_request="Quick Booking Form — name: aj, contact: 1234567890",
            status="COMPLETED",
            final_response="Completed 1 orchestrated step(s): [step_1(reasoning)].",
        )
        db_session.add(stub_run)
        await db_session.flush()
        db_session.add(
            AgentExecutionStep(
                run_id=stub_run.id,
                tenant_id=tenant.id,
                step_order=1,
                step_key="step_1",
                title="Analyze request",
                tool_name=None,
                status="COMPLETED",
            )
        )
        await db_session.commit()

        fake_bindings = {
            "create_booking": SimpleNamespace(kind="openapi"),
            "check_slots": SimpleNamespace(kind="openapi"),
        }
        msg = CanonicalMessage(
            tenant_id=tenant.id,
            agent_id=agent.id,
            channel="web_public",
            external_user_id="u1",
            text="Quick Booking Form — name: aj, contact: 1234567890, details: tomorrow 10am",
        )
        with patch("app.orchestration.planner.create_and_run_orchestration", new=AsyncMock(return_value=stub_run)):
            handled, reply = await _handle_dag_turn(
                db_session,
                msg=msg,
                agent=agent,
                conversation_id=convo.id,
                tool_bindings=fake_bindings,
                customer_profile=None,
                history_user_texts=[],
                is_dry_run=False,
                actions_performed=[],
            )
        assert handled is False
        assert reply == ""


@pytest.mark.asyncio
async def test_customer_profile_matches_canonical_phone_digits(test_session_factory):
    """OTP login with 10-digit mobile resolves canonical +91 profile in same tenant."""
    from app.customers.service import get_or_create_customer_profile
    from app.database.models import CustomerProfile

    async with test_session_factory() as db_session:
        tenant = Tenant(name="Phone Norm Co", slug=f"pnorm-{uuid4().hex[:6]}")
        db_session.add(tenant)
        await db_session.flush()
        seeded = CustomerProfile(
            tenant_id=tenant.id,
            external_user_id="+919820000001",
            phone="+919820000001",
            display_name="Rohan Deshmukh",
            audience_role="patient",
        )
        db_session.add(seeded)
        await db_session.commit()

        resolved = await get_or_create_customer_profile(
            db_session,
            tenant_id=tenant.id,
            external_user_id="9820000001",
            channel="web_public",
        )
        assert resolved.id == seeded.id
        assert resolved.audience_role == "patient"
        assert resolved.display_name == "Rohan Deshmukh"


@pytest.mark.asyncio
async def test_returning_user_with_multiple_sessions_picks_latest_conversation(test_session_factory):
    """Returning customer with >=2 sessions without explicit conversation_id must not raise MultipleResultsFound."""
    from app.orchestration.runtime import run_agent_turn

    async with test_session_factory() as db_session:
        tenant = Tenant(name="Multi Sess Co", slug=f"msess-{uuid4().hex[:6]}")
        db_session.add(tenant)
        await db_session.flush()
        agent = Agent(
            tenant_id=tenant.id,
            name="Support Bot",
            slug=f"sup-{uuid4().hex[:6]}",
            public_slug=f"pub-{uuid4().hex[:6]}",
            system_prompt="Help user",
            llm_provider="mock",
            llm_model="mock-v1",
        )
        db_session.add(agent)
        await db_session.flush()
        db_session.add_all(
            [
                Conversation(
                    tenant_id=tenant.id,
                    agent_id=agent.id,
                    channel="web_public",
                    external_user_id="+919820000001",
                    session_number=1,
                ),
                Conversation(
                    tenant_id=tenant.id,
                    agent_id=agent.id,
                    channel="web_public",
                    external_user_id="+919820000001",
                    session_number=2,
                ),
            ]
        )
        await db_session.commit()

        res = await run_agent_turn(
            db_session,
            CanonicalMessage(
                tenant_id=tenant.id,
                agent_id=agent.id,
                channel="web_public",
                external_user_id="+919820000001",
                text="Hello again",
            ),
        )
        assert res.reply
        assert res.conversation_id is not None
