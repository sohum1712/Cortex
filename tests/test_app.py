"""Run with:  python -m unittest discover -s tests -v"""

import io
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

TEMP = tempfile.mkdtemp(prefix="cortex-test-")
os.environ.update(CORTEX_ENV_FILE="", DATABASE_URL="", BREVO_API_KEY="", MAIL_FROM="",
                  PUBLIC_URL="", DATA_DIR=TEMP, GROQ_API_KEY="test-key", SECRET_KEY="test-secret",
                  INGEST_PER_MINUTE="1000", CHAT_PER_MINUTE="1000", AUTH_PER_MINUTE="1000")

from backend import db  # noqa: E402
from backend.factory import create_app  # noqa: E402
from backend.routes import clean_name  # noqa: E402
from backend.services import RateLimiter  # noqa: E402
from core import llm_rag, loaders  # noqa: E402
from core.loaders import LoadError, _check_public_url, extract_page, load_file  # noqa: E402
from core.ranking import bm25, fuse  # noqa: E402

PASSWORD = "test-password-1"


def docx(text: str) -> bytes:
    body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", body)
    return buffer.getvalue()


def answer(*tokens):
    return mock.patch.object(llm_rag, "stream_answer", side_effect=lambda _: iter(tokens))


class CortexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TEMP, ignore_errors=True)

    def setUp(self):
        with db.connect() as connection:
            connection.execute("DELETE FROM usage")

    def visitor(self, sample=True):
        client = self.app.test_client()
        project = client.get("/api/state").json["project"]
        if sample:
            client.post(f"/api/projects/{project}/sample")
        return client, project

    def new_chat(self, client, project):
        return client.post(f"/api/projects/{project}/chats").json["id"]

    def ask(self, client, chat, message="How much paid vacation do I get?"):
        return client.post(f"/api/chats/{chat}/messages", json={"message": message})

    def signup(self, client, email):
        return client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})

    def test_pages_and_site_files(self):
        client = self.app.test_client()
        for path in ("/", "/app", "/login", "/signup", "/forgot", "/reset", "/privacy", "/terms",
                     "/favicon.ico", "/site.webmanifest", "/robots.txt"):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn("Content-Security-Policy", response.headers)
            response.close()
        self.assertEqual(client.get("/nope").status_code, 404)
        self.assertEqual(client.get("/api/nope").json, {"error": "Not found."})
        self.assertEqual(client.get("/account").status_code, 302)

    def test_visitors_are_isolated(self):
        owner, project = self.visitor()
        stranger, _ = self.visitor(sample=False)
        chat = self.new_chat(owner, project)
        source = owner.get("/api/state").json["sources"][0]["id"]
        self.assertEqual(stranger.delete(f"/api/projects/{project}").status_code, 404)
        self.assertEqual(stranger.delete(f"/api/projects/{project}/sources/{source}").status_code, 404)
        self.assertEqual(stranger.post(f"/api/projects/{project}/sample").status_code, 404)
        self.assertEqual(stranger.delete(f"/api/chats/{chat}").status_code, 404)
        self.assertEqual(self.ask(stranger, chat).status_code, 404)

    def test_projects_and_guest_limit(self):
        client, first = self.visitor()
        second = client.post("/api/projects", json={"name": "Research"}).json["id"]
        self.assertEqual(client.get(f"/api/state?project={second}").json["sources"], [])
        self.assertEqual(client.post("/api/projects", json={"name": "Third"}).status_code, 403)
        client.patch(f"/api/projects/{second}", json={"name": "Renamed"})
        names = [p["name"] for p in client.get("/api/state").json["projects"]]
        self.assertEqual(names, ["My documents", "Renamed"])
        client.delete(f"/api/projects/{second}")
        self.assertEqual(client.get("/api/state").json["project"], first)

    def test_chat_streams_saves_and_titles(self):
        client, project = self.visitor()
        chat = self.new_chat(client, project)
        with answer("24 days ", "[1]"):
            self.assertIn('"done": true', self.ask(client, chat).text)
        state = client.get(f"/api/state?chat={chat}").json
        self.assertEqual(state["messages"][1]["content"], "24 days [1]")
        self.assertTrue(any("vacation" in s["content"] for s in state["messages"][1]["sources"]))
        self.assertEqual(state["chats"][0]["title"], "How much paid vacation do I get?")
        self.assertEqual(state["used"], 1)

    def test_failed_answers_are_not_saved_leaked_or_counted(self):
        client, project = self.visitor()
        chat = self.new_chat(client, project)
        with mock.patch.object(llm_rag, "stream_answer", side_effect=RuntimeError("secret detail")), \
                self.assertLogs("backend.routes", "ERROR"):
            body = self.ask(client, chat).text
        self.assertIn('"error"', body)
        self.assertNotIn("secret detail", body)
        state = client.get("/api/state").json
        self.assertEqual((state["messages"], state["used"]), ([], 0))

    def test_daily_question_limit(self):
        client, project = self.visitor()
        chat = self.new_chat(client, project)
        with mock.patch.dict(os.environ, GUEST_DAILY_QUESTIONS="1"), answer("ok"):
            self.ask(client, chat).get_data()
            self.assertEqual(self.ask(client, chat).status_code, 429)

    def test_signup_keeps_guest_work_and_login_restores_it(self):
        client, project = self.visitor()
        self.assertEqual(self.signup(client, "a@example.com").status_code, 201)
        state = client.get("/api/state").json
        self.assertEqual((state["plan"]["label"], state["project"]), ("Free", project))
        self.assertEqual(len(state["sources"]), 1)
        client.post("/api/auth/logout")
        self.assertNotEqual(client.get("/api/state").json["project"], project)
        other = self.app.test_client()
        wrong = other.post("/api/auth/login", json={"email": "a@example.com", "password": "nope-nope"})
        self.assertEqual(wrong.status_code, 401)
        other.post("/api/auth/login", json={"email": "A@example.com ", "password": PASSWORD})
        self.assertEqual(other.get("/api/state").json["project"], project)
        self.assertEqual(self.signup(self.app.test_client(), "a@example.com").status_code, 409)

    def test_delete_account_removes_data(self):
        client, project = self.visitor()
        self.signup(client, "b@example.com")
        self.assertEqual(client.delete("/api/account", json={"password": "wrong"}).status_code, 403)
        self.assertEqual(client.delete("/api/account", json={"password": PASSWORD}).status_code, 200)
        self.assertIsNone(db.user_by_email("b@example.com"))
        from core.vector_store import VectorStore
        self.assertEqual(VectorStore(project).sources(), [])

    def test_bad_input_and_cross_site(self):
        client, project = self.visitor(sample=False)
        upload = client.post(f"/api/projects/{project}/upload",
                             data={"files": (io.BytesIO(b"not a pdf"), "a.pdf")})
        self.assertEqual(upload.json["results"][0]["status"], "error")
        self.assertEqual(self.signup(client, "not-an-email").status_code, 400)
        cross = client.post("/api/projects", json={"name": "x"},
                            headers={"Origin": "https://evil.example"})
        self.assertEqual(cross.status_code, 403)

    def test_word_and_text_files(self):
        self.assertEqual(load_file("a.docx", docx("Hello Word"))[0].page_content, "Hello Word")
        self.assertEqual(load_file("a.md", b"# Title")[0].page_content, "# Title")
        for name, data in (("a.docx", b"junk"), ("a.txt", b"\0\1\2"), ("a.exe", b"x"), ("a.txt", b" ")):
            with self.assertRaises(LoadError, msg=name):
                load_file(name, data)

    def test_scanned_pdf_uses_ocr(self):
        page = mock.Mock(images=[mock.Mock(data=b"img")])
        page.extract_text.return_value = ""
        reader = mock.Mock(is_encrypted=False, pages=[page])
        with mock.patch.object(loaders, "PdfReader", return_value=reader), \
                mock.patch.object(loaders, "ocr_available", return_value=True), \
                mock.patch.object(loaders, "_ocr", return_value="scanned words"):
            self.assertEqual(load_file("s.pdf", b"%PDF-")[0].page_content, "scanned words")

    def test_keyword_ranking(self):
        documents = {1: "shipping policy", 2: "error code XR-42 means overheating", 3: "holidays"}
        self.assertEqual(bm25("what is XR-42?", documents), [2])
        self.assertEqual(fuse([[1, 2], [2, 3]])[0], 2)

    def test_names_links_and_web_text(self):
        self.assertEqual(clean_name("../../etc/passwd.pdf"), "passwd.pdf")
        self.assertEqual(clean_name("..\\..\\x.pdf"), "x.pdf")
        for url in ("file:///etc/passwd", "http://127.0.0.1/", "http://169.254.169.254/",
                    "http://[::1]/", "http://10.0.0.1/"):
            with self.assertRaises(LoadError, msg=url):
                _check_public_url(url)
        title, text = extract_page("<title>T</title><body><nav>menu</nav><main><p>Real</p></main>")
        self.assertEqual((title, text), ("T", "Real"))

    def test_rate_limiter(self):
        limiter = RateLimiter()
        self.assertEqual([limiter.allow("a", 2) for _ in range(3)], [True, True, False])


class AccountTest(unittest.TestCase):
    """Email links, settings and social sign-in; email and providers are faked."""

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()

    def setUp(self):
        from backend import mail
        self.sent = []
        self.env = mock.patch.dict(os.environ, BREVO_API_KEY="k", MAIL_FROM="x@example.com",
                                   GOOGLE_CLIENT_ID="id", GOOGLE_CLIENT_SECRET="secret")
        self.env.start()
        self.addCleanup(self.env.stop)
        patch = mock.patch.object(mail, "send",
                                  side_effect=lambda to, *rest: self.sent.append((to, rest[-1])))
        patch.start()
        self.addCleanup(patch.stop)

    def account(self, email):
        client = self.app.test_client()
        client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
        return client

    def link(self):
        return self.sent[-1][1].replace("http://localhost", "")

    def test_confirming_email_unlocks_the_full_allowance(self):
        client = self.account("v@example.com")
        self.assertEqual(client.get("/api/state").json["plan"]["questions"], 20)
        self.assertIn("/notice/verified", client.get(self.link()).location)
        self.assertEqual(client.get("/api/state").json["plan"]["questions"], 100)

    def test_password_reset_works_once_and_signs_out_other_devices(self):
        other = self.account("r@example.com")
        client = self.app.test_client()
        unknown = client.post("/api/auth/forgot", json={"email": "nobody@example.com"})
        known = client.post("/api/auth/forgot", json={"email": "r@example.com"})
        self.assertEqual(unknown.json, known.json)
        token = self.link().split("token=")[1]
        body = {"token": token, "password": "brand-new-password"}
        self.assertEqual(client.post("/api/auth/reset", json=body).status_code, 200)
        self.assertEqual(client.post("/api/auth/reset", json=body).status_code, 400)
        self.assertIsNone(other.get("/api/state").json["user"])
        self.assertEqual(client.get("/api/state").json["user"]["email"], "r@example.com")

    def test_profile_password_email_and_export(self):
        client = self.account("p@example.com")
        client.patch("/api/account", json={"name": "Asha"})
        self.assertIn("Asha", client.get("/account").text)
        wrong = client.post("/api/account/password", json={"current": "no", "password": "another-pass"})
        self.assertEqual(wrong.status_code, 403)
        client.post("/api/account/password", json={"current": PASSWORD, "password": "another-pass"})
        client.post("/api/account/email", json={"email": "new@example.com", "current": "another-pass"})
        self.assertEqual(self.sent[-1][0], "new@example.com")
        client.get(self.link())
        self.assertIsNotNone(db.user_by_email("new@example.com"))
        export = client.get("/api/account/export")
        self.assertEqual(export.json["email"], "new@example.com")
        self.assertNotIn("password", export.text)

    def google(self, client, email, subject="g-1"):
        from backend import oauth
        where = client.get("/auth/google").location
        state = where.split("state=")[1]
        profile = {"subject": subject, "email": email, "name": "Gina", "avatar": ""}
        with mock.patch.object(oauth, "fetch_profile", return_value=profile):
            return client.get(f"/auth/google/callback?code=c&state={state}").location

    def test_google_sign_in_creates_then_reuses_an_account(self):
        first = self.app.test_client()
        self.assertEqual(self.google(first, "gina@example.com"), "/app")
        self.assertEqual(first.delete("/api/account/providers/google").status_code, 400)
        second = self.app.test_client()
        self.google(second, "gina@example.com")
        self.assertEqual(second.get("/api/state").json["user"]["name"], "Gina")
        self.assertEqual(second.delete("/api/account", json={"confirm": "DELETE"}).status_code, 200)

    def test_google_never_takes_over_an_unconfirmed_account(self):
        self.account("squat@example.com")
        client = self.app.test_client()
        self.assertIn("confirm-first", self.google(client, "squat@example.com", "g-2"))
        self.assertIsNone(client.get("/api/state").json["user"])

    def test_sign_in_rejects_a_wrong_state(self):
        client = self.app.test_client()
        client.get("/auth/google")
        self.assertIn("signin-failed", client.get("/auth/google/callback?code=c&state=bad").location)
        self.assertEqual(client.get("/auth/github").status_code, 404)


class AnsweringTest(unittest.TestCase):
    def test_hidden_links_are_kept(self):
        from core.loaders import _with_links
        text = _with_links("Portfolio | a@b.com", ["mailto:a@b.com", "https://example.com/me/", "javascript:x"])
        self.assertIn("https://example.com/me/", text)
        self.assertNotIn("javascript", text)
        self.assertEqual(text.count("a@b.com"), 1)

    def test_passages_remember_their_heading(self):
        from langchain_core.documents import Document
        from core.chunking import split
        chunks = split([Document(page_content="# Japan\n\n## Time off\nStaff get 19 days.")], 800, 100)
        self.assertEqual(chunks[0].metadata["section"], "Japan > Time off")

    def test_followup_line_is_removed_from_the_answer(self):
        from core.llm_rag import split_followups
        events = list(split_followups(iter(["The cap is **165** [1].", "\nNE", "XT: Meals? | Notice?"])))
        answer = "".join(v for k, v in events if k == "token")
        self.assertEqual(answer, "The cap is **165** [1].")
        self.assertEqual(events[-1], ("followups", ["Meals?", "Notice?"]))

    def test_model_is_told_which_documents_exist(self):
        from core.llm_rag import build_messages
        prompt = build_messages("what docs do I have", [], [], ["a.pdf", "b.pdf"])[-1].content
        self.assertIn("- a.pdf", prompt)
        self.assertIn("- b.pdf", prompt)


class FallbackTest(unittest.TestCase):
    def test_next_model_is_used_when_one_is_rate_limited(self):
        from unittest import mock
        from core import llm_rag

        class RateLimitError(Exception):
            pass

        def model(name, key):
            fake = mock.Mock()
            if name == llm_rag.settings.GROQ_MODEL:
                fake.stream.side_effect = RateLimitError("per day")
            else:
                fake.stream.return_value = [mock.Mock(content="ok")]
            return fake

        with mock.patch.object(llm_rag, "_model", model):
            self.assertEqual(list(llm_rag.stream_answer([])), ["ok"])


if __name__ == "__main__":
    unittest.main()
