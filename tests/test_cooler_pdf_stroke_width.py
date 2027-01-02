"""Regression for the actual stroked line widths on a controlled A0 PDF.

Use parsed PDF drawing operators, not the unvalidated R13 compliance auditor.
"""
import ezdxf
import pytest
from pypdf import PdfReader
from pypdf.generic import ContentStream

from autocad.scripts.cooler_drawing import write_pdf


def test_cooler_pdf_preserves_three_declared_lineweights(tmp_path):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    weights_mm = (0.50, 0.25, 0.13)
    layout = doc.layouts.new("01-A0")
    layout.page_setup(size=(1189, 841), margins=(0, 0, 0, 0), units="mm")
    for i, mm in enumerate(weights_mm):
        layer = f"W{i}"
        doc.layers.new(layer, dxfattribs={"color": 7, "lineweight": round(mm * 100)})
        y = 100 + 100 * i
        layout.add_line((50, y), (500, y), dxfattribs={"layer": layer})

    path = tmp_path / "widths.pdf"
    write_pdf(doc, path)
    pdf = PdfReader(path)
    stroked = []
    for page in pdf.pages:
        # This synthetic fixture uses untransformed PDF point coordinates.
        # If a renderer changes that contract, fail closed instead of calling
        # raw w values physical widths under an unknown transformation.
        assert float(page.get("/UserUnit", 1)) == 1.0
        stack = []
        width = 1.0
        for operands, op in ContentStream(page.get_contents(), pdf).operations:
            if op == b"q":
                stack.append(width)
            elif op == b"Q":
                assert stack
                width = stack.pop()
            elif op == b"cm":
                assert list(map(float, operands)) == [1, 0, 0, 1, 0, 0]
            elif op == b"Do":
                pytest.fail("Fixture expected direct page strokes, not XObjects")
            elif op == b"w":
                width = float(operands[0])
            elif op in (b"S", b"s", b"B", b"B*", b"b", b"b*"):
                stroked.append(width)
        assert not stack
    assert len(stroked) == len(weights_mm)
    assert stroked == pytest.approx([mm * 72 / 25.4 for mm in weights_mm], abs=0.001)
