from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
from pathlib import Path
from threading import Event
from time import monotonic

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import pytest

from backend.flux_fidelity import accessory_region
from backend.flux_worker import (
    MAX_REQUEST_BYTES, REFERENCE_DESIGNS, AccessoryAnchorMissing, GarmentReference,
    create_app, decode_image, generate_stages, outfit_prompt, outfit_stages, output_size, reference_guidance,
)


def png(size=(180, 640), color=(60, 70, 80)):
    with Image.new("RGB", size, color) as image:
        output = io.BytesIO()
        image.save(output, "PNG")
    return output.getvalue()


def submit(client, *, budget=1_000, cloth_type="tops", person=None):
    return client.post(
        "/internal/tryon",
        data={"budget_ms": str(budget), "cloth_type": cloth_type},
        files={
            "person_image": ("person.png", png() if person is None else person, "image/png"),
            "garment_image": ("garment.png", png(), "image/png"),
        },
    )


def test_real_route_validates_input_and_returns_png():
    def infer(person, garment, _deadline, style):
        assert person.size == garment.size == (180, 640)
        assert style is None
        return Image.new("RGB", output_size(person), "blue")

    with TestClient(create_app(infer)) as client:
        assert client.get("/internal/health").json()["is_mock"] is False
        assert submit(client, cloth_type="bottoms").json()["error"]["code"] == "UNSUPPORTED_CLOTH_TYPE"
        assert submit(client, person=b"invalid").json()["error"]["code"] == "INVALID_INPUT"
        assert submit(client, budget=0).status_code == 400
        assert client.post("/internal/tryon", content=b"", headers={
            "Content-Length": str(MAX_REQUEST_BYTES + 1)
        }).status_code == 400
        result = submit(client)
        assert result.status_code == 200
        assert result.headers["content-type"] == "image/png"
        with Image.open(io.BytesIO(result.content)) as image:
            assert image.size == (240, 864)


def test_timeout_discards_late_png_and_slot_rejects_overlapping_inference():
    started, finish = Event(), Event()

    def infer(person, _garment, _deadline, _style):
        started.set()
        assert finish.wait(4)
        return person.copy()

    with TestClient(create_app(infer)) as client, ThreadPoolExecutor() as pool:
        inflight = pool.submit(submit, client, budget=600)
        try:
            assert started.wait(4)
            busy = submit(client)
            assert busy.status_code == 503
            assert busy.json()["error"]["code"] == "MODEL_BUSY"
            late = inflight.result(timeout=2)
            assert late.status_code == 504
            assert late.json()["error"]["code"] == "INFERENCE_TIMEOUT"
            assert submit(client).json()["error"]["code"] == "MODEL_BUSY"
        finally:
            finish.set()
        # The synthetic worker has to exit before the slot can be reused.
        for _ in range(100):
            if submit(client).status_code == 200:
                break
            Event().wait(0.02)
        else:
            raise AssertionError("Worker did not release its slot")


def test_very_narrow_input_is_bounded_before_padding():
    with decode_image(png((8192, 1))) as image:
        assert image.size == (4096, 256)
        assert output_size(image) == (864, 48)


def test_stage_conditioning_removes_only_selected_clothes_and_keeps_original_face():
    skin, top, trousers = (214, 153, 120), (220, 0, 0), (0, 20, 145)
    neutral = (140, 140, 140)

    class Parser:
        labels = {0: "background", 1: "face", 3: "top", 6: "pants", 13: "hands"}

        def __call__(self, person):
            labels = Image.new("L", person.size)
            draw = ImageDraw.Draw(labels)
            draw.rectangle((150, 45, 245, 165), fill=1)
            draw.rectangle((100, 200, 300, 400), fill=3)
            draw.rectangle((100, 410, 300, 780), fill=6)
            draw.rectangle((80, 355, 99, 400), fill=13)
            return labels

    with Image.new("RGB", (576, 864), "white") as person, Image.new("RGB", (100, 100), "green") as garment:
        draw = ImageDraw.Draw(person)
        draw.rectangle((150, 45, 245, 165), fill=skin)
        draw.rectangle((100, 200, 300, 400), fill=top)
        draw.rectangle((100, 410, 300, 780), fill=trousers)
        draw.rectangle((80, 355, 99, 400), fill=skin)

        def infer(photos, prompt, size, _deadline):
            conditioned = photos[0]
            assert conditioned.getpixel((200, 100)) == skin
            if prompt == "trousers":
                assert conditioned.getpixel((200, 300)) == top
                assert conditioned.getpixel((200, 500)) == neutral
                return Image.new("RGB", size, "black")
            assert conditioned.getpixel((200, 300)) == neutral
            assert conditioned.getpixel((200, 500)) == (0, 0, 0)
            return Image.new("RGB", size, "green")

        stages = [([("lower_body", garment)], "trousers"), ([("upper_body", garment)], "top")]
        with generate_stages(person, stages, monotonic() + 10, infer, Parser()) as result:
            assert result.getpixel((200, 100)) == skin
            assert result.getpixel((88, 375)) == skin
            assert result.getpixel((25, 400)) == (255, 255, 255)
            assert result.getpixel((200, 300)) == (0, 128, 0)
            assert result.getpixel((200, 500)) == (0, 0, 0)
            assert person.getpixel((200, 300)) == top


def test_upper_prompt_keeps_color_tied_to_exact_catalog_reference():
    manifest = Path(__file__).resolve().parents[1] / "assets/studio/manifest.json"
    items = {item["garment_id"]: item for item in json.loads(manifest.read_text(encoding="utf-8"))["items"]}
    ivory = REFERENCE_DESIGNS[items["studio_crew_sweatshirt_01"]["sha256"]]
    black = REFERENCE_DESIGNS[items["studio_crew_sweatshirt_09"]["sha256"]]
    assert ivory.style == black.style == "crew_sweatshirt"
    assert "warm off-white ivory" in reference_guidance(ivory)
    assert "main fabric is black" in reference_guidance(black)
    designs = {"upper_body": ivory}
    assert "warm off-white ivory" in outfit_prompt([("upper_body", None)], designs)
    assert "warm off-white ivory" not in outfit_prompt([("lower_body", None)], designs)
    assert reference_guidance(None) == ""


@pytest.mark.parametrize(("kind", "target_label"), [("skirt", 5), ("shorts", 6)])
def test_short_lower_garment_can_expose_pixels_previously_covered_by_long_pants(kind, target_label):
    trousers, skin, shoes = (28, 32, 38), (205, 160, 135), (236, 235, 235)

    class Parser:
        labels = {0: "background", 3: "top", 5: "skirt", 6: "pants", 14: "legs"}

        def __call__(self, image):
            labels = Image.new("L", image.size)
            draw = ImageDraw.Draw(labels)
            draw.rectangle((100, 190, 300, 410), fill=3)
            if image.getpixel((200, 610)) == skin:
                draw.rectangle((100, 420, 300, 530), fill=target_label)
                draw.rectangle((100, 531, 300, 760), fill=14)
            else:
                draw.rectangle((100, 420, 300, 760), fill=6)
            return labels

    with Image.new("RGB", (576, 864), "white") as person, Image.new("RGB", (80, 80), "blue") as product:
        draw = ImageDraw.Draw(person)
        draw.rectangle((100, 190, 300, 410), fill="navy")
        draw.rectangle((100, 420, 300, 760), fill=trousers)
        draw.rectangle((100, 770, 300, 815), fill=shoes)

        def infer(photos, _prompt, _size, _deadline):
            frame = photos[0].copy()
            changes = ImageDraw.Draw(frame)
            changes.rectangle((100, 190, 300, 410), fill="red")
            changes.rectangle((100, 420, 300, 530), fill="blue")
            changes.rectangle((100, 531, 300, 760), fill=skin)
            changes.rectangle((100, 770, 300, 815), fill="red")
            return frame

        with generate_stages(person, [([(kind, product)], "lower")], monotonic() + 10, infer, Parser()) as result:
            assert result.getpixel((200, 610)) == skin
            assert result.getpixel((200, 475)) == (0, 0, 255)
            assert result.getpixel((200, 260)) == (0, 0, 128)
            assert result.getpixel((200, 790)) == shoes


@pytest.mark.parametrize(("kind", "position", "recognized"), [
    ("headwear", (200, 80), True), ("headwear", (200, 80), False),
    ("belt", (200, 412), False), ("earrings", (143, 153), True),
])
def test_accessory_stage_cannot_repaint_the_selected_upper_and_lower_garments(kind, position, recognized):
    ivory, jeans, old_top, accessory = (250, 241, 221), (56, 103, 151), (10, 14, 49), (20, 20, 20)

    class Parser:
        labels = {0: "background", 1: "face", 3: "top", 6: "pants", 7: "belt", 9: "hat", 17: "jewelry"}

        def __call__(self, image):
            labels = Image.new("L", image.size)
            draw = ImageDraw.Draw(labels)
            draw.rectangle((160, 100, 240, 180), fill=1)
            draw.rectangle((100, 200, 300, 399), fill=3)
            draw.rectangle((100, 410, 300, 770), fill=6)
            if recognized and image.getpixel((0, 0)) == accessory:
                x, y = position
                marker = {"headwear": 9, "belt": 7, "earrings": 17}[kind]
                draw.rectangle((x - 6, y - 6, x + 6, y + 6), fill=marker)
                draw.rectangle((75, 353, 95, 377), fill=marker)
            return labels

    with Image.new("RGB", (576, 864), "white") as person, Image.new("RGB", (100, 100), "gray") as product:
        draw = ImageDraw.Draw(person)
        draw.rectangle((100, 200, 300, 399), fill=old_top)
        draw.rectangle((100, 410, 300, 770), fill=jeans)

        def infer(photos, prompt, size, _deadline):
            if prompt == "top":
                frame = photos[0].copy()
                ImageDraw.Draw(frame).rectangle((100, 200, 300, 399), fill=ivory)
                return frame
            assert photos[0].getpixel((200, 300)) == ivory
            # Deliberately mimic a model that ignores the accessory-only instruction.
            return Image.new("RGB", size, accessory)

        stages = [([("upper_body", product)], "top"), ([(kind, product)], "accessory")]
        with generate_stages(person, stages, monotonic() + 10, infer, Parser()) as result:
            assert result.getpixel(position) == accessory
            assert result.getpixel((200, 300)) == ivory
            assert result.getpixel((200, 560)) == jeans
            assert result.getpixel((200, 155)) == (255, 255, 255)
            assert result.getpixel((35, 400)) == (255, 255, 255)
            assert result.getpixel((85, 365)) == (255, 255, 255)


def test_belt_region_uses_the_dress_waist_when_there_are_no_pants():
    with Image.new("L", (360, 480)) as labels:
        ImageDraw.Draw(labels).rectangle((110, 110, 260, 419), fill=4)
        with accessory_region(labels, {0: "background", 4: "dress"}, "belt") as mask:
            assert mask.getpixel((185, 234)) == 255
            assert mask.getpixel((185, 150)) == 0
            assert mask.getpixel((185, 400)) == 0


def test_dark_dress_hem_mislabeled_as_pants_does_not_move_the_belt_to_the_knees():
    with Image.new("L", (304, 448)) as labels:
        draw = ImageDraw.Draw(labels)
        draw.rectangle((83, 71, 219, 358), fill=4)
        draw.rectangle((104, 343, 189, 405), fill=6)
        with accessory_region(labels, {0: "background", 4: "dress", 6: "pants"}, "belt") as mask:
            assert mask.getpixel((151, 169)) == 255
            assert mask.getpixel((151, 345)) == 0


def test_hat_brim_covers_forehead_and_survives_the_next_accessory_stage():
    skin, brim = (210, 155, 125), (10, 12, 16)

    class Parser:
        labels = {0: "background", 1: "face", 9: "hat", 17: "jewelry"}

        def __call__(self, image):
            labels = Image.new("L", image.size)
            draw = ImageDraw.Draw(labels)
            draw.rectangle((160, 100, 240, 180), fill=1)
            if image.getpixel((200, 110)) == brim:
                draw.rectangle((140, 55, 260, 128), fill=9)
            return labels

    with Image.new("RGB", (576, 864), "white") as person, Image.new("RGB", (80, 80)) as product:
        ImageDraw.Draw(person).rectangle((160, 100, 240, 180), fill=skin)

        def infer(photos, prompt, size, _deadline):
            if prompt == "hat":
                frame = photos[0].copy()
                draw = ImageDraw.Draw(frame)
                draw.rectangle((140, 55, 260, 128), fill=brim)
                draw.point((200, 147), fill="purple")
                return frame
            assert photos[0].getpixel((200, 110)) == brim
            return Image.new("RGB", size, "purple")

        stages = [([("headwear", product)], "hat"), ([("earrings", product)], "earrings")]
        with generate_stages(person, stages, monotonic() + 10, infer, Parser()) as result:
            assert result.getpixel((200, 110)) == brim
            assert result.getpixel((200, 147)) == skin
            assert result.getpixel((200, 300)) == (255, 255, 255)


def test_belt_merges_adjacent_waist_folds_without_repainting_chest_or_hands():
    ivory, folds, buckle, skin = (250, 241, 221), (214, 196, 169), (25, 25, 25), (210, 155, 125)

    class Parser:
        labels = {0: "background", 3: "top", 5: "skirt", 7: "belt", 12: "arms", 13: "hands"}

        def __call__(self, image):
            labels = Image.new("L", image.size)
            draw = ImageDraw.Draw(labels)
            draw.rectangle((125, 205, 290, 396), fill=3)
            draw.rectangle((135, 397, 280, 565), fill=5)
            draw.rectangle((124, 360, 144, 416), fill=13)
            if image.getpixel((200, 370)) == buckle:
                draw.rectangle((143, 362, 274, 379), fill=7)
                draw.rectangle((273, 365, 287, 410), fill=12)
            return labels

    with Image.new("RGB", (576, 864), "white") as person, Image.new("RGB", (80, 80)) as product:
        draw = ImageDraw.Draw(person)
        draw.rectangle((125, 205, 290, 396), fill=ivory)
        draw.rectangle((135, 397, 280, 565), fill="pink")
        draw.rectangle((124, 360, 144, 416), fill=skin)

        def infer(_photos, _prompt, size, _deadline):
            frame = Image.new("RGB", size, "purple")
            draw = ImageDraw.Draw(frame)
            draw.rectangle((125, 342, 289, 405), fill=folds)
            draw.rectangle((142, 362, 275, 379), fill=buckle)
            return frame

        with generate_stages(person, [([("belt", product)], "belt")], monotonic() + 10, infer, Parser()) as result:
            assert result.getpixel((200, 370)) == buckle
            assert result.getpixel((250, 390)) == folds
            assert result.getpixel((200, 260)) == ivory
            assert result.getpixel((135, 375)) == skin
            assert result.getpixel((280, 390)) == ivory
            assert result.getpixel((200, 520)) == (255, 192, 203)


def test_belt_region_includes_waist_under_an_untucked_top():
    with Image.new("L", (304, 448)) as labels:
        draw = ImageDraw.Draw(labels)
        draw.rectangle((75, 65, 229, 226), fill=3)
        draw.rectangle((103, 227, 198, 406), fill=6)
        with accessory_region(labels, {0: "background", 3: "top", 6: "pants"}, "belt") as mask:
            assert mask.getpixel((150, 170)) == 255
            assert mask.getpixel((150, 110)) == 0
            assert mask.getpixel((150, 300)) == 0


def test_belt_region_reaches_above_the_short_skirt_when_top_mask_has_stray_pixels():
    with Image.new("L", (304, 448)) as labels:
        draw = ImageDraw.Draw(labels)
        draw.rectangle((81, 70, 222, 208), fill=3)
        draw.point((153, 342), fill=3)
        draw.rectangle((97, 201, 206, 395), fill=5)
        with accessory_region(labels, {0: "background", 3: "top", 5: "skirt"}, "belt") as mask:
            assert mask.getpixel((150, 175)) == 255
            assert mask.getpixel((150, 130)) == 0
            assert mask.getpixel((150, 250)) == 0


def test_accessory_without_an_anchor_fails_before_full_frame_edit():
    class Parser:
        labels = {0: "background"}

        def __call__(self, image):
            return Image.new("L", image.size)

    with Image.new("RGB", (320, 480)) as person, Image.new("RGB", (80, 80)) as product:
        def infer(*_):
            pytest.fail("The accessory stage must find a local edit region before inference")

        with pytest.raises(AccessoryAnchorMissing, match="headwear"):
            generate_stages(person, [([("headwear", product)], "hat")], monotonic() + 10, infer, Parser())


def test_outfit_route_keeps_references_paired_and_shares_the_single_job_slot(monkeypatch):
    started, finish = Event(), Event()

    def infer_outfit(person, references, _deadline, styles):
        assert [(kind, image.size) for kind, image in references] == [
            ("earrings", (96, 32)), ("upper_body", (180, 640)), ("skirt", (180, 640)),
        ]
        assert [[kind for kind, _ in stage] for stage in outfit_stages(references)] == [
            ["skirt"], ["upper_body"], ["earrings"],
        ]
        assert styles == {"earrings": None, "upper_body": GarmentReference("airism_tee", "blue"), "skirt": None}
        started.set()
        assert finish.wait(4)
        return person.copy()

    shirt = png(color=(20, 45, 80))
    monkeypatch.setitem(REFERENCE_DESIGNS, sha256(shirt).hexdigest(), GarmentReference("airism_tee", "blue"))
    files = [
        ("person_image", ("person.png", png(), "image/png")),
        ("garment_image", ("studs.png", png((96, 32)), "image/png")),
        ("garment_image", ("shirt.png", shirt, "image/png")),
        ("garment_image", ("skirt.png", png(), "image/png")),
    ]
    with TestClient(create_app(lambda person, *_: person.copy(), infer_outfit)) as client, ThreadPoolExecutor() as pool:
        assert client.get("/internal/health").json()["outfit_supported"] is True
        path = "/internal/outfit"
        assert client.post(path, files=files, data={"budget_ms": "3000", "kinds": "earrings,dress,skirt"}).status_code == 400
        job = pool.submit(client.post, path, files=files, data={"budget_ms": "3000", "kinds": "earrings,upper_body,skirt"})
        try:
            assert started.wait(2)
            assert submit(client).json()["error"]["code"] == "MODEL_BUSY"
        finally:
            finish.set()
        assert job.result(timeout=2).status_code == 200


def test_outfit_route_accepts_five_distinct_materials():
    kinds = ["skirt", "upper_body", "headwear", "belt", "earrings"]
    files = [("person_image", ("person.png", png(), "image/png"))]
    files.extend(("garment_image", (f"{kind}.png", png((60 + index, 90)), "image/png"))
                 for index, kind in enumerate(kinds))

    def infer_outfit(person, references, _deadline, _designs):
        assert [(kind, reference.width) for kind, reference in references] == [
            (kind, 60 + index) for index, kind in enumerate(kinds)
        ]
        return person.copy()

    with TestClient(create_app(lambda person, *_: person.copy(), infer_outfit)) as client:
        result = client.post("/internal/outfit", files=files,
                             data={"budget_ms": "3000", "kinds": ",".join(kinds)})
        assert result.status_code == 200
        assert result.headers["content-type"] == "image/png"
