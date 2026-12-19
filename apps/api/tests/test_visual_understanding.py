"""Controlled pixels, exact labels, numeric ground truth and symbolic checks."""
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
import pytest

from app.services import visual_math, visual_understanding


def _canvas():
    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    rows = []
    font = ImageFont.load_default(size=28)

    def text(x, y, value, anchor="mm"):
        draw.text((x, y), value, fill="black", font=font, anchor=anchor)
        box = draw.textbbox((x, y), value, font=font, anchor=anchor)
        rows.append({"text": value, "bbox": [box[0]/800, box[1]/500, box[2]/800, box[3]/500], "confidence": 1.0})

    return image, draw, text, rows


def chart(line=False):
    image, draw, text, rows = _canvas()
    draw.line((100, 55, 100, 430), fill="black", width=3)
    draw.line((100, 430, 730, 430), fill="black", width=3)
    for value in range(0, 41, 10):
        y = 430 - value * 9
        draw.line((92, y, 100, y), fill="black", width=2)
        text(82, y, str(value), "rm")
    data = [(220, 10, "A"), (390, 30, "B"), (560, 20, "C")]
    if line:
        data = [(200, 5, "A"), (340, 15, "B"), (480, 25, "C"), (620, 35, "D")]
        draw.line([(x, 430 - value * 9) for x, value, _ in data], fill="#1266b4", width=6)
    for x, value, label in data:
        if not line:
            draw.rectangle((x - 45, 430 - value * 9, x + 45, 429), fill="#1266b4")
        text(x, 457, label)
    return image, rows, {label: value for _, value, label in data}


def formula(source="2x + 3 = 7"):
    image, draw, text, rows = _canvas()
    text(200, 100, source)
    text(400, 210, "12")
    draw.line((354, 237, 446, 237), fill="black", width=3)
    text(400, 265, "20")
    return image, rows


def diagram(arrows=False):
    image, draw, text, rows = _canvas()
    for box, label in [((70, 180, 220, 250), "Start"), ((330, 180, 480, 250), "Step"), ((590, 180, 740, 250), "End")]:
        draw.rectangle(box, outline="black", width=3)
        text((box[0] + box[2])/2, (box[1] + box[3])/2, label)
    for x0, x1 in [(220, 330), (480, 590)]:
        draw.line((x0, 215, x1, 215), fill="black", width=3)
        if arrows:
            draw.line((x1 - 4, 215, x1 - 21, 203), fill="black", width=3)
            draw.line((x1 - 4, 215, x1 - 21, 227), fill="black", width=3)
    return image, rows


def test_symbolic_formula_validation_and_probability_identity():
    assert visual_math.parse_formula("2x+3=7")["solutions"] == ["2"]
    assert visual_math.parse_formula("x²+2x+1=(x+1)²")["status"] == "identity"
    assert visual_math.parse_formula("0.12+0.08=0.20")["status"] == "numeric_true"
    assert visual_math.parse_formula("2+3=6")["status"] == "numeric_false"
    assert visual_math.parse_formula("P(A|B)=P(A)*P(B|A)/P(B)")["status"] == "probability_identity"
    partial = visual_math.parse_formula("P(B)=0.12+0.08=0.20")
    assert partial["status"] == "partially_verified" and partial["numeric_checks"][0]["equal"]
    assert visual_math.parse_formula("__import__('os')") is None
    assert visual_math.parse_formula("1/0") is None
    assert visual_math.parse_formula("(2^12)^12") is None


def test_fraction_geometry_and_solution_transition():
    pytest.importorskip("cv2")
    im, rows = formula()
    first, _ = visual_understanding.analyze_frame(im, rows)
    fraction = next(item for item in first if item["data"]["recognition"] == "fraction_geometry")
    assert fraction["data"]["result"] == "3/5"
    next_im, next_rows = formula("x = 2")
    second, _ = visual_understanding.analyze_frame(next_im, next_rows)
    frames = [{"id": 0, "t": 1000, "structured": first}, {"id": 1, "t": 3000, "structured": second}]
    assert visual_understanding.connect_derivations(frames) == 1
    assert second[0]["data"]["derivation"]["same_real_solutions"]


@pytest.mark.parametrize("line", [False, True])
def test_digitize_chart_and_reason_about_values(line):
    pytest.importorskip("cv2")
    im, rows, expected = chart(line)
    items, _ = visual_understanding.analyze_frame(im, rows)
    kind = "line_chart" if line else "bar_chart"
    data = next(item["data"] for item in items if item["kind"] == kind)
    values = data["series"][0]["values"] if line else data["values"]
    assert {row["label"] for row in values} == expected.keys()
    assert all(abs(row["value"] - expected[row["label"]]) < 1 for row in values)
    assert ("D" if line else "B") in visual_understanding.answer("哪一项最高", data)
    q = visual_understanding.practice_questions([{"text": "chart evidence", "locator": {"structured": data}, "evidence_id": 1}], 1)[0]
    assert next(o["text"] for o in q["options"] if o["correct"]) == ("D" if line else "B")
    if line:
        compressed = BytesIO()
        im.save(compressed, format="JPEG", quality=45)
        compressed.seek(0)
        decoded, _ = visual_understanding.analyze_frame(Image.open(compressed), rows)
        assert any(item["kind"] == "line_chart" for item in decoded)


def test_diagram_pixel_connectivity_and_path():
    pytest.importorskip("cv2")
    im, rows = diagram(True)
    items, _ = visual_understanding.analyze_frame(im, rows)
    data = next(item["data"] for item in items if item["kind"] == "diagram")
    assert len(data["nodes"]) == 3 and len(data["edges"]) == 2
    labels = {node["id"]: node["label"] for node in data["nodes"]}
    assert {(labels[edge["source"]], labels[edge["target"]]) for edge in data["edges"] if edge["directed"]} == {("Start", "Step"), ("Step", "End")}
    answer = visual_understanding.answer("Start 到 End 的连接路径", data)
    assert "Start" in answer and "Step" in answer and "End" in answer
    question = visual_understanding.practice_questions([{"text": "diagram evidence", "locator": {"structured": data}, "evidence_id": 1}], 1)[0]
    assert next(option["text"] for option in question["options"] if option["correct"]) == "Step"
