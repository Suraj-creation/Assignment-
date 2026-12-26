"""Optional Twilio adapter. It only translates between webhooks and the shared call graph.

Safety: every call goes to TWILIO_TEST_NUMBER, never to a number from the database, so only a
phone whose owner agreed can ring. Requests without a valid Twilio signature are refused.
"""

from fastapi import APIRouter, HTTPException, Request, Response
from twilio.request_validator import RequestValidator
from twilio.rest import Client
from twilio.twiml.voice_response import Gather, VoiceResponse

from . import calls
from .config import settings
from .domain import CallRequest

router = APIRouter(prefix="/twilio")
VOICES = {"en": ("en-IN", "Polly.Raveena"), "hi": ("hi-IN", "Polly.Aditi")}


def call_phone(visit_id: str) -> str:
    """Ring the test phone about this visit. Returns the call id."""
    s = settings()
    if not all((s.twilio_account_sid, s.twilio_auth_token, s.twilio_from_number,
                s.twilio_test_number, s.public_url)):  # fmt: skip
        raise ValueError("Set the TWILIO_* values and PUBLIC_URL in .env first")
    call = calls.new_live_call(visit_id)
    query = f"?visit_id={visit_id}&attempt={call.attempt}&purpose={call.purpose}"
    Client(s.twilio_account_sid, s.twilio_auth_token).calls.create(
        to=s.twilio_test_number,
        from_=s.twilio_from_number,
        url=f"{s.public_url}/twilio/answered/{call.call_id}{query}",
        status_callback=f"{s.public_url}/twilio/status/{call.call_id}{query}",
        timeout=25,
    )
    return call.call_id


async def _verified_form(request: Request) -> dict:
    s = settings()
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = s.public_url + request.url.path + (f"?{request.url.query}" if request.url.query else "")
    signature = request.headers.get("X-Twilio-Signature", "")
    if not s.twilio_auth_token or not RequestValidator(s.twilio_auth_token).validate(url, form, signature):
        raise HTTPException(403, "Invalid Twilio signature")
    return form


def _speak(turn: dict) -> Response:
    response = VoiceResponse()
    language, voice = VOICES[calls.call_language(turn["call_id"])]
    if turn["done"]:
        if turn["say"]:
            response.say(turn["say"], language=language, voice=voice)
        response.hangup()
    else:
        gather = Gather(
            input="dtmf speech", num_digits=1, timeout=6, speech_timeout="auto",
            language=language, action=f"/twilio/reply/{turn['call_id']}", action_on_empty_result=True,
        )  # fmt: skip
        gather.say(turn["say"], language=language, voice=voice)
        response.append(gather)
    return Response(str(response), media_type="application/xml")


@router.post("/answered/{call_id}")
async def answered(call_id: str, visit_id: str, attempt: int, purpose: str, request: Request):
    await _verified_form(request)
    call = CallRequest(call_id=call_id, visit_id=visit_id, attempt=attempt, purpose=purpose)
    return _speak(calls.after_live_turn(calls.start_call(call)))


@router.post("/reply/{call_id}")
async def reply(call_id: str, request: Request):
    form = await _verified_form(request)
    if form.get("Digits"):
        kind, text = "key", form["Digits"]
    elif form.get("SpeechResult"):
        kind, text = "speech", form["SpeechResult"]
    else:
        kind, text = "silence", ""
    return _speak(calls.continue_live_call(call_id, kind, text))


@router.post("/status/{call_id}")
async def status(call_id: str, visit_id: str, attempt: int, purpose: str, request: Request):
    """The call is over. Nobody picked up, or the customer hung up in the middle."""
    form = await _verified_form(request)
    if form.get("CallStatus") in ("no-answer", "busy", "failed", "canceled"):
        call = CallRequest(call_id=call_id, visit_id=visit_id, attempt=attempt, purpose=purpose)
        calls.after_live_turn(calls.start_call(call))
        if calls.is_waiting(call_id):
            calls.continue_live_call(call_id, "no_answer")
    elif calls.is_waiting(call_id):
        calls.continue_live_call(call_id, "hangup")
    return Response(status_code=204)
