"""Socket-free evaluation adapter for the same application handlers.

Only application validation/orchestration is measured. ASGI transport, CORS and
HTTP handling must still be verified separately.
"""
from dataclasses import dataclass
from fastapi import HTTPException
from pydantic import ValidationError
from unittest.mock import patch

from app import main as api
from app.conversation import ConversationStore


@dataclass
class Response:
    status_code: int
    body: dict

    def json(self):
        return self.body


class DirectClient:
    def __enter__(self):
        self._memory = patch.object(api, "conversations", ConversationStore())
        self._memory.start()
        try:
            api.init_db()
            api.init_chinook()
        except Exception:
            self._memory.stop()
            raise
        return self

    def __exit__(self, *args):
        self._memory.stop()

    def post(self, path, json):
        handlers = {
            "/api/ask": (api.AskRequest, api.ask),
            "/api/documents/import": (api.ImportDocumentRequest, api.import_document),
            "/api/formulas/calculate": (api.FormulaCalculationRequest, api.formula_calculation),
        }
        if path not in handlers:
            return Response(404, {"detail": "Unknown direct evaluation route"})
        model, handler = handlers[path]
        try:
            return Response(200, handler(model(**json)))
        except HTTPException as exc:
            return Response(exc.status_code, {"detail": exc.detail})
        except ValidationError as exc:
            return Response(422, {"detail": str(exc)})
