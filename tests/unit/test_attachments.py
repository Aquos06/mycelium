"""A file attached to a chat message: kept by the web gateway, named on the bus by its id, shown to the model by
the gateway, and seen by Main's planner in the turn it arrives in."""

import base64
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from gateway.files import with_files
from gateway.providers.openai_compat import to_openai_messages
from gateway.service import GatewayService
from main.service import NO_WORDS, MainService
from main.thread import ThreadStore
from mycelium_sdk import ChatMessage, CompletionRequest, FileBlock, InMemoryBus, InMemoryKV, Role, TextBlock
from mycelium_sdk.uploads import (
    CUT,
    IMAGE_MAX,
    TEXT_MAX,
    UPLOAD_MAX,
    Attachment,
    FileKind,
    UploadError,
    Uploads,
    clean_name,
    cut_text,
)
from tests.unit.test_gateway import ScriptedProvider, _config, _result
from tests.unit.test_main import TODAY, World, chat, say
from tests.unit.test_web_api import API, _settings
from web.api.server import create_app
from web.convert import office_text
from web.service import WebGateway

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
PDF = b"%PDF-1.7\n" + b"\x00binary\x00" * 4
NOTES = b"milk 85\neggs 120\n"


# ---- the store -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data, kind, media_type",
    [
        (PNG, FileKind.IMAGE, "image/png"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 20, FileKind.IMAGE, "image/jpeg"),
        (b"GIF89a" + b"\x00" * 20, FileKind.IMAGE, "image/gif"),
        (b"RIFF\x10\x00\x00\x00WEBPVP8 ", FileKind.IMAGE, "image/webp"),
        (PDF, FileKind.PDF, "application/pdf"),
        (NOTES, FileKind.TEXT, "text/plain"),
        ("收據：牛奶 85".encode(), FileKind.TEXT, "text/plain"),
    ],
)
def test_what_a_file_is_is_read_from_its_bytes(tmp_path, data, kind, media_type):
    store = Uploads(tmp_path / "up")
    meta = store.save("whatever.exe", data)  # the name decides nothing
    assert (meta.kind, meta.media_type, meta.size) == (kind, media_type, len(data))
    assert store.read(meta.id) == (meta, data) and store.get(meta.id) == meta


@pytest.mark.parametrize(
    "data, error",
    [
        (b"", "the file is empty"),
        (b"MZ\x90\x00\x03\x00", "only a picture"),
        (b"\x81\x02 a control byte: not text in any encoding", "only a picture"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * IMAGE_MAX, "a picture can be 3.6 MB at most"),
        (b"a" * (TEXT_MAX + 1), "a text file can be 256 KB at most"),
    ],
)
def test_a_file_that_cannot_be_attached_is_refused_and_not_kept(tmp_path, data, error):
    store = Uploads(tmp_path / "up")
    with pytest.raises(UploadError, match=error):
        store.save("x", data)
    assert not (tmp_path / "up").exists() or list((tmp_path / "up").iterdir()) == []


@pytest.mark.parametrize("file_id", ["../keys/keys.json", "a" * 31, "A" * 32, "0" * 32, ""])
def test_only_an_id_this_store_gave_reads_a_file(tmp_path, file_id):
    (tmp_path / "keys").mkdir()
    (tmp_path / "keys" / "keys.json").write_text("{}")
    with pytest.raises(UploadError, match="not here any more"):
        Uploads(tmp_path / "up").read(file_id)


def test_a_name_loses_its_folder_and_what_a_header_trips_on():
    assert clean_name("C:\\Users\\h\\photo.png") == "photo.png" and clean_name("../../etc/passwd") == "passwd"
    assert clean_name('a"b<c>\n.txt') == "abc.txt" and clean_name("/") == "file"
    long = clean_name("x" * 300 + ".jpeg")
    assert len(long) == 120 and long.endswith(".jpeg")


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# ---- office files ------------------------------------------------------------------------------------


def workbook() -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    december = book.active
    december.title = "December"
    for row in (["Day", "Item", "Amount"], ["2026-12-01", "coffee", 85], ["2026-12-02", "lunch", 220]):
        december.append(row)
    budget = book.create_sheet("Budget")
    budget.append(["Category", "Limit"])
    budget.append(["Food", 9000])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def word() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading("Trip plan", 1)
    doc.add_paragraph("Fly on the 3rd.")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def slides() -> bytes:
    from pptx import Presentation

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Q4"
    slide.placeholders[1].text = "Revenue up"
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def test_a_workbook_is_kept_as_it_is_and_read_as_a_table_per_sheet(tmp_path):
    store = Uploads(tmp_path, convert=office_text)
    data = workbook()
    meta = store.save("expenses.bin", data)  # what it is comes from the bytes
    assert (
        meta.kind == FileKind.OFFICE
        and meta.media_type.endswith("spreadsheetml.sheet")
        and meta.what == "a spreadsheet"
    )
    assert store.read(meta.id) == (meta, data)  # the download is the file itself
    text = store.text(meta.id)
    december, budget = text.split("## Sheet: Budget")
    assert december.startswith("## Sheet: December") and "coffee" in december and "220" in december
    assert "| Food" in budget and "9000" in budget and "coffee" not in budget

    block = with_files(request(FileBlock(id=meta.id, name=meta.name)), store).messages[0].content[0]
    assert block.type == "text" and block.text == f'<file name="expenses.bin">\n{text}\n</file>'


def test_a_hidden_sheet_is_read_and_called_hidden(tmp_path):
    from openpyxl import Workbook

    book = Workbook()
    book.active.title = "Seen"
    book.active.append(["x", 1])
    hidden = book.create_sheet("Hid")
    hidden.append(["secret", 42])
    hidden.sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    text = office_text("b.xlsx", out.getvalue(), XLSX)
    assert (
        "## Sheet: Seen\n" in text and "## Sheet: Hid (hidden)" in text and "secret" in text and "(empty)" not in text
    )


def test_a_file_that_takes_too_long_is_given_up_on_in_words():
    with pytest.raises(UploadError, match="too large to read: it took more than 0.01 seconds"):
        office_text("huge.xlsx", workbook(), XLSX, timeout=0.01)


def test_word_and_powerpoint_are_read_too(tmp_path):
    store = Uploads(tmp_path, convert=office_text)
    doc, deck = store.save("plan.docx", word()), store.save("q4.pptx", slides())
    assert (doc.what, deck.what) == ("a Word document", "slides")
    assert "Trip plan" in store.text(doc.id) and "Fly on the 3rd." in store.text(doc.id)
    assert "Q4" in store.text(deck.id) and "Revenue up" in store.text(deck.id)


def zipped(**parts: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name.replace("__", "/"), data)
    return out.getvalue()


@pytest.mark.parametrize(
    "data, error",
    [
        (zipped(readme=b"just a zip"), "only a picture"),
        (b"PK\x03\x04 not a zip at all", "only a picture"),
        (zipped(xl__workbook__xml=b"not a workbook"), "only a picture"),  # the part's name is xl/workbook.xml
        (zipped(**{"xl/workbook.xml": b"<not-a-workbook/>"}), "could not be opened"),
        (zipped(**{"xl/workbook.xml": b"0" * (65 * 1024 * 1024)}), "unpacks to more than"),
    ],
)
def test_a_zip_that_is_not_an_office_file_or_cannot_be_opened_is_refused_and_not_kept(tmp_path, data, error):
    with pytest.raises(UploadError, match=error):
        Uploads(tmp_path / "up", convert=office_text).save("book.xlsx", data)
    assert not (tmp_path / "up").exists() or list((tmp_path / "up").iterdir()) == []


def test_without_a_reader_an_office_file_is_refused(tmp_path):
    with pytest.raises(UploadError, match="a spreadsheet cannot be read here"):
        Uploads(tmp_path).save("book.xlsx", workbook())


def test_a_long_file_is_cut_at_a_line_and_says_so():
    text = "\n".join(f"| row {i} | {i * 7} |" for i in range(40_000))
    cut = cut_text(text)
    assert len(cut.encode()) <= TEXT_MAX and cut.endswith(CUT)
    assert cut.removesuffix(CUT).splitlines()[-1].endswith("|")  # no row cut in half
    assert cut_text("short") == "short"


# ---- the web gateway --------------------------------------------------------------------------------


def web(tmp_path, uploads=True):
    bus = InMemoryBus()
    gw = WebGateway(bus, uploads=Uploads(tmp_path / "up", convert=office_text) if uploads else None)
    return TestClient(create_app(gw, _settings())), bus


def test_a_file_is_uploaded_then_named_by_a_message_and_never_put_on_the_bus(tmp_path):
    client, bus = web(tmp_path)
    with client:
        up = client.post(f"{API}/chat/uploads", params={"name": "receipt.png"}, content=PNG)
        assert up.status_code == 200
        meta = up.json()
        assert meta == {
            "id": meta["id"],
            "name": "receipt.png",
            "kind": "image",
            "media_type": "image/png",
            "size": len(PNG),
        }
        notes = client.post(f"{API}/chat/uploads", params={"name": "list.txt"}, content=NOTES).json()

        got = client.get(f"{API}/chat/uploads/{meta['id']}")
        assert got.content == PNG and got.headers["content-type"] == "image/png"
        assert got.headers["x-content-type-options"] == "nosniff"

        sent = client.post(f"{API}/chat", json={"text": " what did i buy? ", "attachments": [meta["id"], notes["id"]]})
        assert sent.status_code == 200
        only = client.post(f"{API}/chat", json={"attachments": [meta["id"]]})  # a picture with no words
        assert only.status_code == 200
        book = client.post(f"{API}/chat/uploads", params={"name": "expenses.xlsx"}, content=workbook())
        assert book.status_code == 200 and book.json()["kind"] == "office"
    first, second = (d for _, d in bus.events("sense.chat"))
    assert first["text"] == "what did i buy?" and first["attachments"] == [meta, notes]
    assert second["text"] == "" and second["attachments"] == [meta]
    assert base64.b64encode(PNG).decode() not in str(bus.published)


def test_what_the_upload_and_the_message_refuse(tmp_path):
    client, bus = web(tmp_path)
    gone = "0" * 32
    with client:
        r = client.post(f"{API}/chat/uploads", params={"name": "x.exe"}, content=b"MZ\x90\x00\x03")
        assert r.status_code == 422 and "only a picture" in r.json()["error"]
        assert client.post(f"{API}/chat/uploads", content=PNG).status_code == 422  # no name
        r = client.post(f"{API}/chat/uploads", params={"name": "big"}, content=b"a" * (UPLOAD_MAX + 1))
        assert r.status_code == 413
        assert client.get(f"{API}/chat/uploads/{gone}").status_code == 404
        assert client.get(f"{API}/chat/uploads/..%2Fkeys.json").status_code == 404
        r = client.post(f"{API}/chat", json={"text": "look", "attachments": [gone]})
        assert r.status_code == 404 and "not here any more" in r.json()["error"]
        assert client.post(f"{API}/chat", json={"text": "look", "attachments": ["nope"]}).status_code == 422
        assert client.post(f"{API}/chat", json={"text": "x", "attachments": [gone] * 2}).status_code == 422
        assert (
            client.post(f"{API}/chat", json={"text": "x", "attachments": [f"{i:032x}" for i in range(5)]}).status_code
            == 422
        )
        assert client.post(f"{API}/chat", json={"text": "  "}).status_code == 422
    assert bus.events("sense.chat") == []


def test_the_files_of_one_message_must_fit_one_model_call(tmp_path):
    client, bus = web(tmp_path)
    pdf = b"%PDF-1.7\n" + b"x" * (9 * 1024 * 1024)
    with client:
        ids = [
            client.post(f"{API}/chat/uploads", params={"name": f"{i}.pdf"}, content=pdf).json()["id"] for i in range(3)
        ]
        r = client.post(f"{API}/chat", json={"text": "read these", "attachments": ids})
        assert r.status_code == 413 and "20 MB together; these are 27 MB" in r.json()["error"]
        assert client.post(f"{API}/chat", json={"text": "read these", "attachments": ids[:2]}).status_code == 200
    assert len(bus.events("sense.chat")) == 1


def test_a_file_taken_off_a_message_is_forgotten(tmp_path):
    client, _ = web(tmp_path)
    with client:
        meta = client.post(f"{API}/chat/uploads", params={"name": "r.png"}, content=PNG).json()
        assert client.delete(f"{API}/chat/uploads/{meta['id']}").status_code == 204
        assert client.get(f"{API}/chat/uploads/{meta['id']}").status_code == 404
        assert client.delete(f"{API}/chat/uploads/{meta['id']}").status_code == 404
    assert list((tmp_path / "up").iterdir()) == []


def test_a_gateway_with_no_uploads_folder_says_so(tmp_path):
    client, _ = web(tmp_path, uploads=False)
    with client:
        r = client.post(f"{API}/chat/uploads", params={"name": "a.png"}, content=PNG)
        assert r.status_code == 400 and "WEB_UPLOADS_DIR" in r.json()["error"]


# ---- the model gateway ------------------------------------------------------------------------------


def request(*blocks):
    return CompletionRequest(slot="planner", messages=[ChatMessage(role=Role.USER, content=list(blocks))])


def test_the_gateway_reads_each_file_into_what_the_vendor_takes(tmp_path):
    store = Uploads(tmp_path)
    png, pdf, txt = store.save("r.png", PNG), store.save("bill.pdf", PDF), store.save("list.txt", NOTES)
    req = request(*(FileBlock(id=f.id, name=f.name) for f in (png, pdf, txt)), TextBlock(text="what is this?"))
    image, document, text, words = with_files(req, store).messages[0].model_dump(mode="json")["content"]
    b64 = base64.b64encode(PNG).decode()
    assert image == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}}
    assert document["type"] == "document" and document["title"] == "bill.pdf"
    assert document["source"]["media_type"] == "application/pdf"
    assert text == {"type": "text", "text": '<file name="list.txt">\nmilk 85\neggs 120\n\n</file>'}
    assert words == {"type": "text", "text": "what is this?"}

    plain = CompletionRequest(slot="planner", messages=[ChatMessage(role=Role.USER, content="hi")])
    assert with_files(plain, None) is plain  # nothing attached: nothing read, no folder needed


def test_a_file_that_is_gone_is_said_to_the_model_and_no_folder_refuses_the_call(tmp_path):
    req = request(FileBlock(id="0" * 32, name="r.png"), TextBlock(text="look"))
    gone, words = with_files(req, Uploads(tmp_path)).messages[0].content
    assert gone.type == "text" and "r.png is not kept any more" in gone.text and words.text == "look"
    with pytest.raises(ValueError, match="GATEWAY_UPLOADS"):
        with_files(req, None)


@pytest.mark.parametrize(
    "data, expected",
    [
        ("品項,金額\n牛奶,85\n".encode("cp950"), "牛奶,85"),  # a CSV from Excel on Traditional Chinese Windows
        ("item\tamount\ncafé\t85\n".encode("utf-16"), "café\t85"),  # Excel's "Unicode Text"
        ("café 85\n".encode("cp1252"), "café 85"),
        (b"\xef\xbb\xbfmilk 85\n", "milk 85"),  # UTF-8 with a byte-order mark
    ],
)
def test_a_text_file_in_another_encoding_is_read_into_utf8_and_kept_as_it_was(tmp_path, data, expected):
    store = Uploads(tmp_path)
    meta = store.save("list.csv", data)
    assert meta.kind == FileKind.TEXT and store.read(meta.id)[1] == data
    assert expected in store.text(meta.id)
    block = with_files(request(FileBlock(id=meta.id, name=meta.name)), store).messages[0].content[0]
    assert expected in block.text and block.text.startswith('<file name="list.csv">')


def test_a_removed_file_is_forgotten_whole(tmp_path):
    store = Uploads(tmp_path, convert=office_text)
    book = store.save("b.xlsx", workbook())
    assert len(list(tmp_path.iterdir())) == 3 and store.delete(book.id)
    assert list(tmp_path.iterdir()) == [] and not store.delete(book.id)
    with pytest.raises(UploadError):
        store.delete("../x")


async def test_the_provider_gets_the_picture_and_the_bus_only_its_id(tmp_path):
    store = Uploads(tmp_path)
    png = store.save("r.png", PNG)
    bus = InMemoryBus()
    claude = ScriptedProvider("claude", "claude-sonnet-5-5", [_result("a receipt")])
    svc = GatewayService(bus, _config(), InMemoryKV(), providers={("planner", "claude"): claude}, env={}, uploads=store)
    await svc.start()
    req = request(FileBlock(id=png.id, name="r.png"), TextBlock(text="what is this?"))
    reply = await bus.request("rpc.llm.complete", req.model_dump(mode="json"))
    await svc.drain()
    assert reply["ok"] and reply["text"] == "a receipt"
    assert claude.requests[0].messages[0].content[0].type == "image"
    assert base64.b64encode(PNG).decode() not in str(bus.published)  # not in a trace either


def test_an_openai_shaped_vendor_gets_one_message_of_parts():
    b64 = base64.b64encode(PNG).decode()
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
        {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf", "data": "x"},
            "title": "bill.pdf",
        },
        {"type": "text", "text": "what is this?"},
    ]
    (msg,) = to_openai_messages("", [{"role": "user", "content": content}])
    image, pdf, words = msg["content"]
    assert msg["role"] == "user" and image == {
        "type": "image_url",
        "image_url": {"url": f"data:image/png;base64,{b64}"},
    }
    assert pdf["type"] == "text" and "bill.pdf" in pdf["text"] and "cannot read a PDF" in pdf["text"]
    assert words == {"type": "text", "text": "what is this?"}
    # a text file's words and the question about it: one message, a plain string (a strict template takes no two)
    filed = [{"type": "text", "text": '<file name="l.txt">\nmilk\n</file>'}, {"type": "text", "text": "what is on it?"}]
    assert to_openai_messages("", [{"role": "user", "content": filed}]) == [
        {"role": "user", "content": '<file name="l.txt">\nmilk\n</file>\n\nwhat is on it?'}
    ]
    # after tool results, what the user side adds is still one message of its own
    mixed = [
        {"type": "tool_result", "tool_use_id": "t1", "content": "ok"},
        {"type": "text", "text": "a"},
        {"type": "text", "text": "b"},
    ]
    assert to_openai_messages("", [{"role": "user", "content": mixed}]) == [
        {"role": "tool", "tool_call_id": "t1", "content": "ok"},
        {"role": "user", "content": "a\n\nb"},
    ]


# ---- Main ------------------------------------------------------------------------------------------


async def main_world() -> World:
    bus = InMemoryBus()
    world = World(bus, [])
    await world.start()
    world.svc = MainService(bus, ThreadStore(InMemoryKV(), max_turns=10), today=lambda: TODAY, tz="Asia/Taipei")
    await world.svc.start()
    return world


def attached(text: str, *files: Attachment):
    msg = chat(text)
    msg.data["attachments"] = [f.model_dump(mode="json") for f in files]
    return msg


RECEIPT = Attachment(id="a" * 32, name="receipt.png", kind="image", media_type="image/png", size=48)
BILL = Attachment(id="b" * 32, name="bill.pdf", kind="pdf", media_type="application/pdf", size=900)


LIST = Attachment(id="c" * 32, name="budget.xlsx", kind="office", media_type=XLSX, size=5000)


def files_in(request: dict) -> list[list[str]]:
    """Per message of a planner request, the names of the files it shows."""
    return [
        [b["name"] for b in m["content"] if b["type"] == "file"] if isinstance(m["content"], list) else []
        for m in request["messages"]
    ]


async def test_main_shows_the_planner_a_file_with_the_message_and_keeps_it_for_the_follow_up(tmp_path):
    w = await main_world()
    w.llm_script = [say("A receipt: milk 85."), say("March is 4200."), say("April is 3900."), say("Sure.")]
    await w.send("sense.chat", attached("what did i buy?", RECEIPT, BILL).data)
    await w.send("sense.chat", attached("and the March total here?", LIST).data)
    await w.send("sense.chat", chat("and April?").data)
    await w.send("sense.chat", chat("thanks").data)

    first, second, third, fourth = w.llm_requests
    picture, pdf, words = first["messages"][-1]["content"]
    assert picture == {"type": "file", "id": RECEIPT.id, "name": "receipt.png"}
    assert pdf == {"type": "file", "id": BILL.id, "name": "bill.pdf"}
    assert words["type"] == "text" and "what did i buy?" in words["text"]
    assert "[attached: receipt.png (a picture), bill.pdf (a PDF)]" in words["text"]
    # the next message still has the last one's files in front of it (an answer to "which module?" does too)
    assert files_in(second) == [["receipt.png", "bill.pdf"], [], ["budget.xlsx"]]
    # after that the picture and the PDF are only named; the spreadsheet stays for as long as it is the latest
    assert files_in(third) == [[], [], ["budget.xlsx"], [], []]
    assert files_in(fourth)[2] == ["budget.xlsx"] and sum(map(len, files_in(fourth))) == 1
    assert "[attached: receipt.png (a picture), bill.pdf (a PDF)]" in third["messages"][0]["content"]


async def test_a_file_with_no_words_is_still_a_message(tmp_path):
    w = await main_world()
    w.llm_script = [say("That is a receipt.")]
    await w.send("sense.chat", attached("", RECEIPT).data)
    (req,) = w.llm_requests
    assert (
        req["messages"][-1]["content"][0]["id"] == RECEIPT.id and NO_WORDS in req["messages"][-1]["content"][1]["text"]
    )
    assert w.bus.events("out.say")[-1][1]["text"] == "That is a receipt."

    await w.send(
        "sense.chat",
        attached(
            "",
        ).data,
    )  # nothing at all: not a turn
    await w.send("sense.chat", {**chat("").data, "attachments": [{"id": "nope"}]})  # not a file: not one either
    assert len(w.llm_requests) == 1
