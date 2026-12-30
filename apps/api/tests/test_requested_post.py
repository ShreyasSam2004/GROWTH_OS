"""A post the owner asks for in their own words: what is posted, where, when, and that nothing else is."""
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import connect
from sqlalchemy import func, select

from growthos.agent import orchestrator, owner_post
from growthos.agent.llm import Usage
from growthos.core.errors import Conflict, Invalid
from growthos.models import Approval, Campaign, SocialPost
from growthos.services import campaigns as camp
from growthos.services import creative, requested_post, social
from growthos.services.common import get_org
from growthos.services.content import RequestedPost

TZ = ZoneInfo("Asia/Kolkata")


def ask(c, request, **more):
    r = c.post("/api/social/posts", json={"request": request, **more})
    assert r.status_code == 200, r.text
    return r.json()


def approve(c, made):
    return c.post(f"/api/approvals/{made['approval']['id']}/decision", json={"approve": True})


def day(db, ahead):
    return social.now(db).astimezone(TZ).date() + timedelta(days=ahead)


class Says:
    """A model that gives fixed readings of the request."""
    name, simulated = "says", True

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def structured(self, task, instructions, data, schema):
        self.asked.append(instructions)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return RequestedPost.model_validate({"caption": "We are closed on Monday", "design": {"image": {"headline": "Closed on Monday"}}, **a}), Usage()


def test_the_owner_gets_exactly_that_post(org, client_for):
    c = client_for(org)
    made = ask(c, "Post on Instagram tomorrow at 6 pm: we are closed for Pongal on 14 January")
    assert made["own_words"] and made["time_from"] == "you"
    (p,) = made["approval"]["payload"]["posts"]
    assert (p["platform"], p["text"]) == ("instagram", "We are closed for Pongal on 14 January")  # no hashtags or links added
    with org.session() as db:
        due = datetime.combine(day(db, 1), datetime.min.time(), TZ).replace(hour=18)
        assert datetime.fromisoformat(p["at"]) == due and db.scalar(select(func.count()).select_from(SocialPost)) == 1
        assert db.scalar(select(SocialPost.status)) == "draft" and social.due_ids(db) == []
    assert approve(c, made).status_code == 200
    with org.session() as db:
        row = db.scalar(select(SocialPost))
        assert (row.status, row.scheduled_at) == ("scheduled", due)


def test_now_means_when_it_is_approved(org, client_for):
    c = client_for(org)
    made = ask(c, "Post this right now on Facebook and Instagram: Our office is open again")
    assert "as soon as you approve it" in made["approval"]["summary"]
    with org.session() as db:
        assert set(db.scalars(select(SocialPost.status))) == {"draft"}
    assert approve(c, made).status_code == 200
    with org.session() as db:
        assert list(db.scalars(select(SocialPost.status))) == ["published", "published"]
        assert db.scalar(select(Campaign.status)) == "completed"


def test_words_can_be_corrected_before_a_post_that_goes_out_on_approval(org, client_for):
    c = client_for(org)
    made = ask(c, "Post now on Instagram: We are open til 8")
    post = c.get("/api/social/posts").json()[0]
    assert post["timing"] == "now"
    assert c.patch(f"/api/social/posts/{post['id']}", json={"caption": "We are open till 8"}).status_code == 200
    assert approve(c, made).status_code == 409  # that approval was for the old words
    again = c.post(f"/api/campaigns/{made['campaign_id']}/submit").json()
    assert again["payload"]["content"]["timing"] == "now" and c.post(f"/api/approvals/{again['id']}/decision", json={"approve": True}).status_code == 200
    with org.session() as db:
        assert db.scalar(select(SocialPost.caption).where(SocialPost.status == "published")) == "We are open till 8"


def test_a_chosen_time_is_kept_or_not_used_at_all(org, client_for):
    c = client_for(org)
    made = ask(c, "Post on Instagram tomorrow at 9 am: Walk in today until 5 pm")
    with org.session() as db:
        db.scalar(select(SocialPost)).scheduled_at = social.now(db) - timedelta(minutes=1)
        db.flush()
        row = db.scalar(select(Campaign))
        with pytest.raises(Conflict, match="has passed"):
            camp.request_approval(db, row)
        db.rollback()
    late = uuid.UUID(c.get("/api/social/posts").json()[0]["id"])
    assert approve(c, made).status_code == 200
    with org.session() as db:
        p = db.get_one(SocialPost, late)
        p.simulated, p.scheduled_at = False, social.now(db) - timedelta(hours=7)  # held back by a pause
        db.flush()
        p.approved_hash = social.content_hash(social.payload(db, p))
    with org.session() as db:
        assert social.publish(db, late) == "failed" and "time you chose" in db.get_one(SocialPost, late).error


def test_a_day_without_a_time_and_no_day_at_all(org):
    with org.session() as db:
        r = RequestedPost(date=day(db, 3).isoformat())
        at, timing, who = requested_post.posting_time(db, r)
        assert at.astimezone(TZ).date() == day(db, 3) and (timing, who) == ("fixed", "agent")
        at, timing, who = requested_post.posting_time(db, RequestedPost())
        assert at > social.now(db) and (timing, who) == ("auto", "agent")


@pytest.mark.parametrize(("ahead", "clock", "says"), [(-1, "10:00", "has passed"), (120, "", "90 days"), (1, "29:00", "could not work out")])
def test_impossible_times_are_questioned(org, ahead, clock, says):
    with org.session() as db, pytest.raises(Invalid, match=says):
        requested_post.posting_time(db, RequestedPost(date=day(db, ahead).isoformat(), time=clock))


def test_only_a_clock_time_means_the_next_one(org, monkeypatch):
    with org.session() as db:
        t = datetime(2027, 1, 4, 15, 0, tzinfo=TZ)
        monkeypatch.setattr(requested_post, "now", lambda _: t)
        assert requested_post.posting_time(db, RequestedPost(time="18:00"))[0] == t.replace(hour=18)
        assert requested_post.posting_time(db, RequestedPost(time="09:00"))[0] == t.replace(day=5, hour=9)


def test_changed_wording_is_sent_back_and_never_called_the_owners_own(org):
    request = "Post on Instagram: We are closed on Monday"
    with org.session() as db:
        llm = Says({"own_words": True, "caption": "We are closed on Monday, sorry!", "hashtags": ["Closed"]}, {"own_words": True, "hashtags": ["Closed"]})
        made = requested_post.prepare(db, llm, request=request)
        p = social.posts_of(db, made.campaign.id)[0]
        assert len(llm.asked) == 2 and "word for word" in llm.asked[1] and made.own_words and (p.caption, list(p.hashtags)) == ("We are closed on Monday", [])
        made = requested_post.prepare(db, Says({"own_words": True, "caption": "Closed on Tuesday"}), request=request)
        assert not made.own_words


def test_what_cannot_be_done_is_said_and_leaves_nothing_behind(org, client_for):
    c = client_for(org)
    for request, says in (("Post on LinkedIn: Hello everyone", "LinkedIn"), ("Post an Instagram story: Hello everyone", "stories"), ("Post on Instagram", "Say what the post should say"),
                          ("Post on Instagram: Share and tag a friend to win a prize", "likes, shares or tags"), ("Create 4 posts for Instagram", "Plan posts")):
        r = c.post("/api/social/posts", json={"request": request})
        assert r.status_code == 422 and says in r.json()["error"]["message"], r.text
    with org.session() as db:
        assert db.scalar(select(func.count()).select_from(Campaign)) == 0 and db.scalar(select(func.count()).select_from(Approval)) == 0


def test_their_photo_is_used_as_it_is(org, make_org, client_for):
    import io

    from PIL import Image

    def photo(t):
        buf = io.BytesIO()
        Image.new("RGB", (900, 900), "#c02020").save(buf, "PNG")
        with t.session() as db:
            return str(creative.upload(db, "photo", buf.getvalue(), "Team.png").id)

    c, mine = client_for(org), photo(org)
    made = ask(c, "Post on Instagram: Meet our team", photo_id=mine)
    pic = Image.open(io.BytesIO(c.get(f"/api/social/media/{made['approval']['payload']['posts'][0]['media_id']}").content))
    red = pic.getpixel((540, 1100))
    assert red[0] > 170 and red[1] < 60  # the photo reaches almost to the bottom, with no words over it
    assert c.post("/api/social/posts", json={"request": "Post a reel on Instagram: Meet our team", "photo_id": mine}).status_code == 422
    assert c.post("/api/social/posts", json={"request": "Post on Instagram: Meet our team", "photo_id": photo(make_org())}).status_code == 404


def test_other_languages_stay_in_the_caption(org):
    with org.session() as db:
        words = "हम सोमवार को बंद हैं"
        made = requested_post.prepare(db, Says({"own_words": True, "caption": words, "design": {"image": {"headline": words}}}), request=f"Post on Instagram: {words}")
        p = social.posts_of(db, made.campaign.id)[0]
        assert p.caption == words and p.design["image"]["headline"] == get_org(db).name


def test_who_may_ask_and_who_may_approve(org, client_for):
    made = ask(client_for(org, "marketer"), "Post on Instagram now: We are open today")
    assert approve(client_for(org, "marketer"), made).status_code == 403
    assert client_for(org, "viewer").post("/api/social/posts", json={"request": "Post on Instagram now: Hello all"}).status_code == 403


def test_the_agent_understands_it_too(org):
    with org.session() as db:
        rid = orchestrator.create_run(db, "Post on Instagram that we are closed for Pongal on 14 January", user_id=org.user_id).id
    assert orchestrator.execute_run(org.id, rid) == "waiting_approval"
    with org.session() as db:
        (p,) = db.scalars(select(SocialPost))
        assert (p.platform, p.caption) == ("instagram", "We are closed for Pongal on 14 January")
        assert db.scalar(select(func.count()).select_from(Approval).where(Approval.status == "pending")) == 1


def test_a_live_post_goes_only_where_the_business_is_connected(make_org, monkeypatch):
    live = make_org(mode="live")
    connect(live, "meta_ads", page_id="1", page_token="t", access_token="t")
    with live.session() as db:
        assert requested_post._connected(db) == ["facebook"]


@pytest.mark.parametrize(("text", "words", "own"), [
    ("post xyz in insta", "xyz", True), ("Post “Sale: 20 left” on facebook now", "Sale: 20 left", True), ("post happy new year on insta tomorrow at 9am", "happy new year", True),
    ("Post about our new office on Facebook on 5 Jan", "our new office", False), ("Share on facebook that we are open 10 am to 5 pm on 14 January", "we are open 10 am to 5 pm on 14 January", True)])
def test_the_scripted_reader(text, words, own):
    assert owner_post.split(text)[1:] == (words, own) and owner_post.is_request(text)


def test_the_scripted_reader_is_not_slowed_by_odd_text():
    import time as clock

    t = clock.perf_counter()
    for text in ("post " + " " * 2400 + "x", "post x " + "tomorrow at 9 am " * 140, "post x" + ", " * 1200 + "y", "post " + "insta , " * 300, "post " + "a " * 1200 + "that"):
        owner_post.split(text)
    assert clock.perf_counter() - t < 2


