"""Pictures and videos made by AI: what is asked for, what it may cost, who has to see it first, and how it is labelled."""
import base64
import io
import json
import uuid
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
import respx
from conftest import connect
from PIL import Image
from sqlalchemy import func, select

from growthos.adapters import google_ai, meta, standin
from growthos.adapters.types import PostSpec
from growthos.agent.llm import Usage
from growthos.config import get_settings
from growthos.core import ffmpeg
from growthos.core.errors import Conflict, Invalid, ProviderError
from growthos.core.security import content_hash
from growthos.models import Approval, Campaign, MediaAsset, MediaJob, SocialPost, UsageRecord
from growthos.services import ai_media, autopilot, creative, requested_post, social
from growthos.services import campaigns as camp
from growthos.services.common import api_spend, budget_month
from growthos.services.content import Clip, ImageDesign, PlannedPost, PostDesign, RequestedPost
from growthos.worker import jobs

MAKE = f"{google_ai.URL}/interactions"
SCENE = "Solar panels on the flat roof of a house, seen from the side in morning light."


def jpeg(colour="#88aacc", size=(1638, 2048)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG")
    return out.getvalue()


def answer(data, kind="image"):
    return {"id": "x", "steps": [{"type": "thought", "content": [{"type": "text", "text": "Hm"}]}, {"type": "model_output", "content": [{"type": kind, "data": base64.b64encode(data).decode()}]}]}


def post(n=1, format_="image", **kw):
    design = PostDesign(image=ImageDesign(template="ai", scene=f"{SCENE} Number {n}.", headline=f"Ask us number {n}")) if format_ == "image" else PostDesign(clip=Clip(scene=SCENE, headline="A quiet morning"))
    return PlannedPost(platforms=["facebook", "instagram"], format=format_, caption=f"We visit and give a written quote. Post {n}.", design=design, alt_text="Panels on a roof", **kw)


@pytest.fixture
def live(make_org, monkeypatch):
    """A real business that has connected Google AI and Meta."""
    t = make_org(mode="live")
    connect(t, "google_ai", api_key="G-KEY")
    connect(t, "meta_ads", access_token="USER", page_id="77", instagram_id="88", page_access_token="PAGE")
    monkeypatch.setattr(get_settings(), "public_api_url", "https://grow.example.com/api")
    monkeypatch.setattr("time.sleep", lambda s: None)
    return t


@pytest.fixture
def held(monkeypatch):
    """Orders wait until the test runs them."""
    waiting = []
    monkeypatch.setitem(jobs.JOBS, "make_media", lambda org, job: waiting.append((org, job)))

    def run():
        while waiting:
            jobs.make_media(*waiting.pop(0))
    return run


def plan(t, *posts, ask=True):
    with t.session() as db:
        c = social.create_plan(db, name="Plan", theme="", posts=list(posts) or [post()], per_week=7)
        return c.id, camp.request_approval(db, c).id if ask else None


# ---------------------------------------------------------------- what is sent to Google


@respx.mock
def test_requests_to_google():
    api = google_ai.GoogleMedia({"api_key": "G-KEY"})
    call = respx.post(MAKE).respond(json=answer(b"picture"))
    assert api.image("A roof", "4:5") == b"picture"
    sent = call.calls[0].request
    body = json.loads(sent.content)
    assert sent.headers["x-goog-api-key"] == "G-KEY" and "KEY" not in str(sent.url) and body["store"] is False and body["model"] == get_settings().google_image_model
    assert body["response_format"] == {"type": "image", "mime_type": "image/jpeg", "aspect_ratio": "4:5", "image_size": "2K"}
    call.respond(json=answer(b"film", "video"))
    assert api.video("A roof", 8) == b"film"
    assert json.loads(call.calls[1].request.content)["response_format"] == {"type": "video", "aspect_ratio": "9:16", "duration": "8s", "resolution": "720p"}
    call.respond(json={"steps": [{"type": "model_output", "content": [{"type": "text", "text": "No"}]}]})
    with pytest.raises(ProviderError, match="safety rules"):
        api.image("Something", "4:5")


@respx.mock
def test_a_lost_answer_is_not_asked_for_again():
    call = respx.post(MAKE).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderError) as e:
        google_ai.GoogleMedia({"api_key": "k"}).video("A roof", 8)
    assert call.call_count == 1 and not ai_media._refused(e.value)


def test_the_description_keeps_words_and_famous_faces_out(org):
    with org.session() as db:
        for text in (ai_media.picture_prompt(db, SCENE), ai_media.video_prompt(db, SCENE, "")):
            assert SCENE in text and "Chennai" in text and "Do not show any text" in text and "do not resemble any real or famous person" in text
        assert "Nobody speaks" in text


# ---------------------------------------------------------------- one order


@respx.mock
def test_an_order_is_paid_for_once_and_kept(live, held):
    call = respx.post(MAKE).respond(json=answer(jpeg()))
    design = post().design.model_dump()
    with live.session() as db:
        first, again = social.make_media(db, "image", design), social.make_media(db, "image", design)
        assert isinstance(first, MediaJob) and first.id == again.id and call.call_count == 0 and api_spend(db) == 0
    held()
    with live.session() as db:
        done = social.make_media(db, "image", design)
        assert isinstance(done, MediaAsset) and done.ai and not done.simulated and (done.width, done.height) == creative.POST
        other = post().design
        other.image.headline = "Different words on it"
        assert social.make_media(db, "image", other.model_dump()).id != done.id  # the words changed, the picture is still ours
        assert call.call_count == 1 and api_spend(db) == ai_media.cost("image")
        other.image.take = 2
        assert isinstance(social.make_media(db, "image", other.model_dump()), MediaJob)


@respx.mock
@pytest.mark.parametrize(("reply", "paid"), [(httpx.Response(403, json={"error": {"message": "Billing is off"}}), False), (httpx.ReadTimeout("slow"), True), (httpx.Response(200, json={"steps": []}), True),
                                             (httpx.Response(200, json=answer(b"not a picture")), True)])
def test_a_failed_order_says_so_and_waits_for_a_person(live, client_for, reply, paid):
    call = respx.post(MAKE).mock(side_effect=[reply, httpx.Response(200, json=answer(jpeg()))])
    c = client_for(live)
    jid = c.post("/api/social/media/make", json={"design": post().design.model_dump()}).json()["job_id"]
    got = c.get(f"/api/social/media/jobs/{jid}").json()
    assert got["status"] == "failed" and got["error"] and "G-KEY" not in got["error"]
    with live.session() as db:
        assert ai_media.sweep(db) == [] and call.call_count == 1
        assert api_spend(db) == (ai_media.cost("image") if paid else 0)
    assert c.post(f"/api/social/media/jobs/{jid}/retry").status_code == 200
    assert c.get(f"/api/social/media/jobs/{jid}").json()["status"] == "done" and call.call_count == 2


@respx.mock
def test_the_monthly_limit_stops_an_order_before_it_is_sent(live, held):
    call = respx.post(MAKE).respond(json=answer(jpeg()))
    with live.session() as db:
        budget_month(db).api_limit = Decimal(3)
        jid = social.make_media(db, "image", post().design.model_dump()).id
    held()
    with live.session() as db:
        j = db.get_one(MediaJob, jid)
        assert j.status == "failed" and "monthly data and AI limit" in j.error and call.call_count == 0 and api_spend(db) == 0


def test_an_order_whose_worker_died_is_closed_not_repeated(live, held):
    with live.session() as db:
        a, b = (social.make_media(db, "image", post(n).design.model_dump()) for n in (1, 2))
        a.status, a.started_at = "making", ai_media.utcnow() - timedelta(minutes=16)
        b.ordered_at = a.ordered_at = ai_media.utcnow() - timedelta(minutes=16)
        db.flush()
        assert ai_media.sweep(db) == [b.id]
        db.refresh(a)
        assert a.status == "failed" and "not repeated" in a.error


# ---------------------------------------------------------------- plans that wait for their pictures


@respx.mock
def test_nobody_approves_a_picture_they_have_not_seen(live, held, client_for):
    respx.post(MAKE).respond(json=answer(jpeg()))
    cid, aid = plan(live, post(1), post(2))
    c = client_for(live)
    refused = c.post(f"/api/approvals/{aid}/decision", json={"approve": True})
    assert refused.status_code == 409 and "still being made" in refused.json()["error"]["message"]
    waiting = c.get("/api/approvals").json()[0]["payload"]["posts"]
    assert all(p["media_id"] is None and p["media_job"] for p in waiting)
    held()
    ready = c.get("/api/approvals").json()[0]
    assert ready["id"] == str(aid) and all(p["media_id"] and "media_job" not in p for p in ready["payload"]["posts"])
    assert c.post(f"/api/approvals/{aid}/decision", json={"approve": True}).status_code == 200
    with live.session() as db:
        assert {p.status for p in social.posts_of(db, cid)} == {"scheduled"}


@respx.mock
def test_a_plan_with_a_failed_picture_can_be_refused_or_mended(live, client_for):
    respx.post(MAKE).mock(side_effect=[httpx.Response(400, json={"error": {"message": "No"}}), httpx.Response(200, json=answer(jpeg()))])
    _, aid = plan(live)
    c = client_for(live)
    r = c.post(f"/api/approvals/{aid}/decision", json={"approve": True})
    assert r.status_code == 409 and "could not be made" in r.json()["error"]["message"]
    jid = c.get("/api/approvals").json()[0]["payload"]["posts"][0]["media_job"]
    c.post(f"/api/social/media/jobs/{jid}/retry")
    assert c.post(f"/api/approvals/{aid}/decision", json={"approve": True}).status_code == 200


@respx.mock
def test_a_picture_finished_while_the_post_was_being_saved_is_not_forgotten(live, held):
    respx.post(MAKE).respond(json=answer(jpeg()))
    cid, aid = plan(live)
    with live.session() as db:  # the order ends without the post hearing of it
        jid = db.scalar(select(MediaJob.id))
        ai_media.make(db, jid)
        db.get_one(MediaJob, jid).ordered_at -= timedelta(minutes=2)
    with live.session() as db:
        assert ai_media.sweep(db) == [jid]
    jobs.make_media(live.id, jid)
    with live.session() as db:
        assert all(p.media_id for p in social.posts_of(db, cid)) and not camp.unfinished(db, db.get_one(Approval, aid).payload) and ai_media.sweep(db) == []


@respx.mock
def test_the_standing_permission_waits_for_the_pictures(live, held, monkeypatch):
    respx.post(MAKE).respond(json=answer(jpeg()))

    class Writer:
        name, simulated = "writer", False

        def structured(self, task, rules, data, schema):
            assert data["ai_pictures"] and "Use the ai template" in rules
            return schema(theme="Roofs", posts=[post(n) for n in range(data["posts_needed"])]), Usage()

    monkeypatch.setattr(social, "get_llm", lambda mode: Writer())
    with live.session() as db:
        autopilot.save_policy(db, autopilot.Policy(enabled=True, publish="auto", posts_per_week=3, reels=False), user_id=live.user_id, actor="Owner")
        assert autopilot.fill_calendar(db) is None
        a = db.scalars(select(Approval).where(Approval.kind == "launch_campaign")).one()
        assert a.status == "pending"
    held()
    with live.session() as db:
        a = db.get_one(Approval, a.id)
        assert a.status == "executed" and "standing permission" in a.decision_note and set(db.scalars(select(SocialPost.status))) == {"scheduled"}


@respx.mock
def test_an_approved_post_only_takes_a_picture_that_exists(live, client_for):
    respx.post(MAKE).respond(json=answer(jpeg()))
    _, aid = plan(live)
    c = client_for(live)
    c.post(f"/api/approvals/{aid}/decision", json={"approve": True})
    p = c.get("/api/social/posts").json()[0]
    design = {**p["design"], "image": {**p["design"]["image"], "scene": "A man on a ladder cleaning a panel."}}
    r = c.patch(f"/api/social/posts/{p['id']}", json={"design": design})
    assert r.status_code == 409 and "Make the new picture first" in r.json()["error"]["message"]
    made = c.post("/api/social/media/make", json={"design": design}).json()
    assert c.get(f"/api/social/media/jobs/{made['job_id']}").json()["status"] == "done"
    assert c.post("/api/social/media/make", json={"design": design}).json()["media_id"]
    assert c.patch(f"/api/social/posts/{p['id']}", json={"design": design}).json()["status"] == "scheduled"


@respx.mock
def test_adverts_wait_too(live, held):
    respx.post(MAKE).respond(json=answer(jpeg(size=(2048, 2048))))
    copy = {"primary_text": "We visit, look at your roof and give you a written quote.", "headline": "Rooftop solar near you", "design": {"template": "ai", "scene": SCENE, "headline": "Solar near you"},
            "variants": [{"primary_text": "Ask every provider the same three questions.", "headline": "Three questions", "design": {"template": "ai", "scene": SCENE + " At dusk.", "headline": "Three questions"}}]}
    with live.session() as db:
        content = creative.prepare_ads(db, copy)
        c = Campaign(org_id=live.id, name="Ads", channel="meta_ads", segment="b2c", content=content, status="draft", budget_total=Decimal(0))
        db.add(c)
        db.flush()
        cid = c.id
        assert camp.unfinished(db, {"content": content}) and not content["media_id"] and content["variants"][0]["media_job"]
    held()
    with live.session() as db:
        content = db.get_one(Campaign, cid).content
        assert content["media_id"] and content["variants"][0]["media_id"] and not content["media_job"] and not camp.unfinished(db, {"content": content})
        assert db.get_one(MediaAsset, uuid.UUID(content["media_id"])).width == 1080


# ---------------------------------------------------------------- without a connection, and by choice


def test_without_google_the_writer_is_told_to_design_instead(make_org):
    t = make_org(mode="live")
    with t.session() as db:
        assert ai_media.uses(db) == {"ai_pictures": False, "ai_videos": False}
        assert ai_media.misuse("image", post().design, **ai_media.uses(db)) and "ai template" in ai_media.picture_rules(False)
        with pytest.raises(Exception, match="Google AI"):
            social.make_media(db, "image", post().design.model_dump())


def test_the_owner_can_turn_it_off(org, client_for):
    c = client_for(org)
    assert c.get("/api/social").json()["ai_media"] | {"picture_cost": 0, "second_cost": 0} == {"demo": True, "connected": True, "pictures": True, "videos": True, "picture_cost": 0, "second_cost": 0}
    assert client_for(org, "viewer").put("/api/social/ai-media", json={"pictures": False, "videos": False}).status_code == 403
    assert client_for(org, "viewer").post("/api/social/media/make", json={"design": post().design.model_dump()}).status_code == 403
    assert c.put("/api/social/ai-media", json={"pictures": False, "videos": False}).status_code == 200
    c.post("/api/social/plans", json={"theme": "Answer common questions", "posts": 3, "reels": 1})
    with org.session() as db:
        assert not db.scalar(select(func.count()).select_from(MediaAsset).where(MediaAsset.ai))


def test_the_demo_uses_samples_and_never_calls_them_ai(org, client_for, monkeypatch):
    labels = []
    real = creative.draw_over
    monkeypatch.setattr(creative, "draw_over", lambda shot, design, brand, size, label, logo=None: labels.append(label) or real(shot, design, brand, size, label, logo))
    c = client_for(org)
    c.post("/api/social/plans", json={"theme": "Answer common questions", "posts": 3, "reels": 1})
    with org.session() as db:
        rows = list(db.scalars(select(MediaAsset).where(MediaAsset.ai)))
        assert rows and all(m.simulated for m in rows) and set(labels) == {creative.SAMPLE}
        assert {m.kind for m in rows} == {"source", "image", "reel"} and api_spend(db) == 0
        assert db.scalar(select(func.count()).select_from(UsageRecord).where(UsageRecord.provider == "google_ai", UsageRecord.simulated)) >= 3
        source = next(m for m in rows if m.kind == "source")
    assert c.get(f"/api/social/media/{source.id}").status_code == 404  # without its label nobody gets to see it


def test_bad_descriptions_are_stopped_before_they_cost_anything(org, client_for):
    c = client_for(org)
    for design in ({"image": {"template": "ai", "scene": "", "headline": "Hello"}}, {"image": {"template": "ai", "scene": SCENE, "headline": "Get rich with 100% guaranteed returns"}}):
        assert c.post("/api/social/media/make", json={"design": design}).status_code == 422
    with org.session() as db:
        assert not db.scalar(select(func.count()).select_from(MediaAsset))
        with pytest.raises(Invalid):
            creative.picture(db, ImageDesign(template="ai", scene=SCENE, headline="नमस्ते"))
        assert not db.scalar(select(func.count()).select_from(MediaAsset))


def test_the_owners_photo_is_used_as_it_is(live):
    class Reads:
        name, simulated = "reads", False

        def structured(self, task, rules, data, schema):
            return RequestedPost(caption="Our new office", design=PostDesign(image=ImageDesign(template="ai", scene=SCENE))), Usage()

    with live.session() as db:
        photo = creative.upload(db, "photo", jpeg(), "Office")
        c = requested_post.prepare(db, Reads(), request="Post this photo of our new office", photo_id=photo.id).campaign
        p = social.posts_of(db, c.id)[0]
        assert p.design["image"]["template"] == "photo" and p.media_id and not db.get_one(MediaAsset, p.media_id).ai and not db.scalar(select(MediaJob))


# ---------------------------------------------------------------- the label


@respx.mock
def test_every_ai_picture_carries_its_label(live, held):
    respx.post(MAKE).respond(json=answer(jpeg()))
    seen = post().design.model_dump()
    with live.session() as db:
        social.make_media(db, "image", seen)
    held()
    with live.session() as db:
        m = social.make_media(db, "image", seen)
        img = Image.open(io.BytesIO(m.data))
        assert b"compositeWithTrainedAlgorithmicMedia" in img.info["xmp"]
        assert img.getpixel((60, 74)) != img.getpixel((1000, 74))  # the words "Made with AI" sit in the corner


@respx.mock
def test_meta_is_told():
    api = meta.MetaSocial({"access_token": "USER", "page_id": "77", "instagram_id": "88", "page_access_token": "PAGE"})
    graph = f"https://graph.facebook.com/{get_settings().meta_graph_version}"
    ig = respx.post(f"{graph}/88/media").respond(json={"id": "c1"})
    for ai in (True, False):
        api.create(PostSpec("instagram", "image", "Hello", "https://x.example.com/a.jpg", "Alt", ai))
    assert [json.loads(c.request.content).get("is_ai_generated") for c in ig.calls] == [True, None]
    respx.post(f"{graph}/77/photos").respond(json={"id": "5", "post_id": "77_5"})
    respx.get(f"{graph}/77_5").respond(json={"permalink_url": "https://facebook.com/p"})
    label = respx.post(f"{graph}/77_5").respond(json={"success": True})
    photo = PostSpec("facebook", "image", "Hello", "https://x.example.com/a.jpg", "Alt", True)
    assert api.publish(photo, "").note == "" and json.loads(label.calls[0].request.content) == {"is_ai_generated": True}
    label.respond(400, json={"error": {"message": "No", "code": 100}})
    done = api.publish(photo, "")
    assert done.ref == "77_5" and "turn on the AI label" in done.note
    reel = respx.post(f"{graph}/77/video_reels").respond(json={"success": True})
    respx.get(f"{graph}/v1").respond(json={"permalink_url": "https://facebook.com/r"})
    api.publish(PostSpec("facebook", "reel", "Hello", "https://x.example.com/a.mp4", "Alt", True), "v1")
    assert json.loads(reel.calls[0].request.content)["is_ai_generated"] is True


def test_a_finished_video_has_the_right_size_and_its_sound(tmp_path, real_video):
    raw = standin.SimMedia({}).video("A roof", 4)
    brand = creative.Brand(name="Power World", primary="#14573f", accent="#f2b134")
    data, seconds, still = creative.finish_clip(raw, creative.draw_cover("A quiet morning", brand, creative.LABEL))
    path = tmp_path / "out.mp4"
    path.write_bytes(data)
    found = ffmpeg.probe(path)
    assert found.video and found.sound and 3.5 < seconds < 4.6 and Image.open(io.BytesIO(still)).size == (540, 960)


def test_changing_an_order_needs_a_new_look(org):
    """The approval names the finished file, so swapping it afterwards breaks the approval."""
    cid, aid = plan(org)
    with org.session() as db:
        p = social.posts_of(db, cid)[0]
        p.media_id = social.make_media(db, "image", post(9).design.model_dump()).id
        db.flush()
        assert content_hash(camp.snapshot(db, db.get_one(Campaign, cid))) != db.get_one(Approval, aid).payload_hash
        with pytest.raises(Conflict, match="changed"):
            camp.decide(db, aid, True, user_id=org.user_id, actor="Owner")


def test_a_running_order_is_not_started_twice(live, held):
    with live.session() as db:
        j = social.make_media(db, "image", post().design.model_dump())
        with pytest.raises(Conflict):
            ai_media.restart(db, j)
