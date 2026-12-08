"""Shared fakes: no network in the default test run."""

import httpx
import pytest
from mock_enterprise.api import create_app as create_enterprise_app
from mock_enterprise.data import demo_backend

from app.care.analyst import AnalystOutput
from app.care.conversation import CareConversation, CareDeps
from app.care.handover import SummaryOutput
from app.care.session import CareSession
from app.care.store import MemoryStore
from app.care.systems import EnterpriseSystems
from tests.fake_chat import ScriptedChatModel


def analyst_reads(*reads: dict):
    """A classifier returning the given reads in order (then repeating the last)."""
    queue = list(reads)

    async def classify(transcript: str) -> AnalystOutput:
        base = {"category": "unclear", "sentiment": 0.0, "frustration": "low", "confidence": 0.9,
                "customer_goal": "", "entities": {}}
        read = queue.pop(0) if len(queue) > 1 else queue[0]
        return AnalystOutput(**(base | read))

    return classify


async def fixed_summary(record: str) -> SummaryOutput:
    return SummaryOutput(issue_summary="Summary from the model.", customer_wants="A resolution.",
                         suggested_next_action="Call the customer back.", open_questions=[])


def make_systems():
    """The mock enterprise API in-process: (its fixtures, a client wired to it). No sockets, same HTTP contract."""
    state = demo_backend()
    transport = httpx.ASGITransport(app=create_enterprise_app(state, token=""))
    return state, EnterpriseSystems("http://enterprise", transport=transport)


@pytest.fixture
def enterprise():
    return make_systems()


@pytest.fixture
def store():
    return MemoryStore()


@pytest.fixture
def make_conv(store, enterprise):
    state, systems = enterprise

    def make(script, *, classify=None, summarize=fixed_summary, channel="text"):
        model = ScriptedChatModel(script=list(script))
        deps = CareDeps(chat_model=model, store=store, classify=classify, summarize=summarize, systems=systems)
        conv = CareConversation(CareSession(channel=channel), deps)
        conv.model = model  # for assertions on what the model was sent
        conv.enterprise = state  # the mock systems' data, for assertions on what the actions changed
        return conv
    return make
