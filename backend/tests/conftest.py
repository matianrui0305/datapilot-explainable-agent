"""Default regression tests never consume a user's configured online API.

Provider tests explicitly monkeypatch settings and HTTP transports. Real calls
belong to live_smoke.py --run, not a normal pytest invocation.
"""
import os
from pathlib import Path
import uuid
import pytest

os.environ['DEEPSEEK_ENABLED'] = 'false'
os.environ['DENSE_EMBEDDING_ENABLED'] = 'false'
os.environ['DATAPILOT_CONVERSATION_PATH'] = str(Path(__file__).resolve().parents[2] / 'outputs' / f'unused-test-session-{uuid.uuid4().hex}.json')


@pytest.fixture(autouse=True)
def isolate_application_conversations(monkeypatch):
    from app import main
    from app.conversation import ConversationStore
    monkeypatch.setattr(main, 'conversations', ConversationStore())
